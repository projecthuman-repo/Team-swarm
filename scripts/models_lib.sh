#!/usr/bin/env bash
# The models that fit this computer (PHC-fit round, A1; docs/MODELS.md). Sourced by
# scripts/product_lib.sh; works with bash 3.2, and needs no Python and no jq: `make doctor`
# runs before anything is built.
#   deploy/models.catalog.toml   what the product knows
#   deploy/.local/models.toml    what this machine's developer added (git ignores it)
CATALOG=deploy/models.catalog.toml
OWN_MODELS="$LOCAL/models.toml"
REST_MB=3000 # what the other containers take of the memory (measured, scripts/doctor.sh)
FIELDS="name tag bytes gpu_mb ram_mb window per_1k_mb context strength auto roles digest temperature top_p top_k edit_format editor_edit_format reasoning_tag license"

catalog_rows() { # both files: a line for each model, its FIELDS between tabs, `-` for none
  local files="$CATALOG"
  [ ! -f "$OWN_MODELS" ] || files="$files $OWN_MODELS"
  # shellcheck disable=SC2086 # two names without a space
  awk -v fields="$FIELDS" '
    function put(  i, line) {
      if (!open) return
      for (i = 1; i <= n; i++) line = line (i > 1 ? "\t" : "") (f[i] in v ? v[f[i]] : "-")
      print line
      split("", v); open = 0
    }
    BEGIN { n = split(fields, f, " ") }
    /^\[\[model\]\]/ { put(); open = 1; next }
    /^[a-z_0-9]+ *=/ {
      key = $0; sub(/ *=.*/, "", key)
      value = $0; sub(/^[^=]*= */, "", value)
      if (value ~ /^"/) { sub(/^"/, "", value); sub(/".*/, "", value) } else sub(/ *#.*/, "", value)
      if (value != "") v[key] = value
    }
    END { put() }' $files 2> /dev/null
}
model_row() { # $1 = a name of the catalogue, or a tag: its line
  catalog_rows | awk -F '\t' -v one="$1" '$1 == one || $2 == one { print; exit }'
}
field() { # $1 = a line of catalog_rows, $2 = one of FIELDS: its value, empty for none
  local i=1 name
  for name in $FIELDS; do
    if [ "$name" = "$2" ]; then
      cut -f "$i" <<< "$1" | sed 's/^-$//'
      return
    fi
    i=$((i + 1))
  done
}

# --- the machine ---------------------------------------------------------------------------
machine_gpus() { # a line for each NVIDIA card: index, name, MiB in all, MiB free
  nvidia-smi --query-gpu=index,name,memory.total,memory.free --format=csv,noheader,nounits 2> /dev/null \
    | awk -F ', *' 'NF == 4 && $3 + 0 > 0 { printf "%s\t%s\t%d\t%d\n", $1, $2, $3, $4 }'
}
runtime_mb() { # MiB the containers may use: on a Mac that is their virtual machine
  local bytes
  bytes="$("$RUNTIME" info --format '{{.MemTotal}}' 2> /dev/null || "$RUNTIME" info --format '{{.Host.MemTotal}}' 2> /dev/null)"
  bytes="${bytes//[!0-9]/}"
  echo $((${bytes:-0} / 1048576))
}
is_mac() { [ "$(uname -s)" = Darwin ]; }
server_holds() { # MiB of graphics memory that our model server has filled itself: not a stranger's
  curl -sf --noproxy '*' -m 5 "$(ollama_url)/api/ps" 2> /dev/null | tr ',{' '\n\n' \
    | sed -n 's/.*"size_vram" *: *\([0-9]*\).*/\1/p' | awk '{ s += $1 } END { printf "%d", s / 1048576 }'
}
server_is_elsewhere() { # MODEL_SERVER=host with an address that is none of this machine's
  local base host
  base="$(ollama_url)" host="${base#*://}" host="${host%%/*}" host="${host%:*}"
  case "$host" in localhost | 127.* | host.docker.internal | "[::1]") return 1 ;; esac
  { ip -o addr 2> /dev/null || ifconfig 2> /dev/null; } | tr ' /' '\n\n' | grep -qxF -- "$host" && return 1
  [ "$("$RUNTIME" network inspect bridge 2> /dev/null | sed -n 's/.*"[Gg]ateway": *"\([0-9.]*\)".*/\1/p' | head -1)" != "$host" ]
}
far_machine() { # MODEL_SERVER=remote: the machine at the end of the tunnel, asked by SSH
  local said rc what name total free n=0 sum=0 best=0 whole=0 held memory=0 cores="?" cards="" mac=""
  KIND=elsewhere ROOM=0
  said="$(./scripts/model_remote.sh look 2>&1)" rc=$?
  if [ "$rc" != 0 ]; then
    [ "$rc" = 3 ] && said="make start connects it first"
    MACHINE="$(chosen MODEL_SSH) was not measured: $said; $MACHINE"
    return
  fi
  while IFS=$'\t' read -r what name total free; do
    case "$what" in
      gpu)
        case "$total$free" in "" | *[!0-9]*) continue ;; esac
        n=$((n + 1)) sum=$((sum + free)) whole=$((whole + total))
        [ "$free" -le "$best" ] || best="$free"
        cards="$cards$name, $total MiB, $free free; " ;;
      memory) memory="${name//[!0-9]/}" memory="${memory:-0}" ;;
      processors) cores="${name//[!0-9]/}" ;;
      mac) mac=1 ;;
    esac
  done <<< "$said"
  MACHINE="$cards$(chosen MODEL_SSH) has $cores processors, $memory MiB of memory; $MACHINE"
  if [ "$n" -gt 0 ]; then
    KIND=gpu held="$(server_holds)" sum=$((sum + ${held:-0}))
    [ "$sum" -le "$whole" ] || sum="$whole"
    ROOM=$((sum - (n - 1) * 1024))
    [ "$ROOM" -ge "$best" ] || ROOM="$best"
  elif [ -n "$mac" ] && [ "$memory" -gt 0 ]; then KIND=mac ROOM=$((memory * 2 / 3))
  elif [ "$memory" -gt 0 ]; then KIND=processor ROOM=$((memory - 1024)); fi
}
# -> KIND (gpu | mac | processor | elsewhere), ROOM (MiB a model may take), MACHINE (in words)
machine() { # $1 = MODEL_SERVER's value, $2 = MiB free on the best card, as a container saw it
  local limit all n=0 sum=0 best=0 whole=0 held name total free
  KIND=processor
  all="$(runtime_mb)"
  ROOM=$((all - REST_MB))
  [ "$ROOM" -gt 0 ] || ROOM=0
  MACHINE="$(getconf _NPROCESSORS_ONLN 2> /dev/null || sysctl -n hw.ncpu 2> /dev/null || echo '?') processors, $all MiB of memory for containers"
  if [ "$1" = remote ]; then
    MACHINE="here: $MACHINE"
    far_machine
    return
  fi
  if [ "$1" = host ] && server_is_elsewhere; then
    KIND=elsewhere ROOM=0
    MACHINE="the model server is on another machine, $(ollama_url), which was not measured; here: $MACHINE"
    return
  fi
  if [ "$1" = host ] && is_mac; then
    KIND=mac
    total=$(($(sysctl -n hw.memsize 2> /dev/null || echo 0) / 1048576))
    # what the graphics part may take of it: Apple's own limit, or the one its owner set
    limit="$(sysctl -n iogpu.wired_limit_mb 2> /dev/null || echo 0)"
    ROOM=$((total * 2 / 3))
    [ "${limit:-0}" -le 0 ] || ROOM="$limit"
    MACHINE="a Mac with $total MiB of shared memory, $ROOM of it for its graphics part; $MACHINE"
    return
  fi
  [ "$1" = container-nvidia ] || { [ "$1" = host ] && command -v nvidia-smi > /dev/null; } || return 0
  while IFS=$'\t' read -r _ name total free; do
    [ -n "$name" ] || continue
    n=$((n + 1)) sum=$((sum + free)) whole=$((whole + total))
    [ "$free" -le "$best" ] || best="$free"
    MACHINE="$name, $total MiB, $free free; $MACHINE"
  done <<< "$(machine_gpus)"
  if [ "$n" -gt 0 ]; then
    KIND=gpu held="$(server_holds)"
    [ "${held:-0}" -le 0 ] || MACHINE="$MACHINE; the model server holds $held MiB of the cards itself"
    sum=$((sum + ${held:-0}))
    [ "$sum" -le "$whole" ] || sum="$whole"
    if [ "$n" = 1 ]; then ROOM="$sum"
    else # a model that is spread over the cards leaves the server its part of each
      ROOM=$((sum - (n - 1) * 1024))
      [ "$ROOM" -ge "$best" ] || ROOM="$best"
    fi
  elif [ "${2:-0}" -gt 0 ]; then
    KIND=gpu ROOM="$2"
    MACHINE="a graphics card, $2 MiB free; $MACHINE"
  fi
}
need_mb() { # $1 = a line of the catalogue: MiB it needs here, with the window that is set
  local mb window want per
  if [ "$KIND" = processor ]; then mb="$(field "$1" ram_mb)"; else mb="$(field "$1" gpu_mb)"; fi
  window="$(field "$1" window)" per="$(field "$1" per_1k_mb)" want="$(chosen OLLAMA_CONTEXT_LENGTH)"
  want="${want//[!0-9]/}"
  if [ "${want:-0}" -gt 0 ] && [ -n "$window" ]; then
    mb=$((mb + (want - window) / 1024 * ${per:-0}))
    if [ "$want" -gt 32768 ] && [ "$window" -le 32768 ]; then mb=$((mb + 1280)); fi # its working memory
  fi
  echo "${mb:-0}"
}
fits() { [ "$KIND" = elsewhere ] || [ "$1" -le "$ROOM" ]; } # $1 = MiB; what was not measured is not refused
fitting() { # the lines of those that fit here, the weakest first
  local row
  catalog_rows | awk -F '\t' '{ print $9 "\t" $0 }' | sort -n | cut -f 2- | while IFS= read -r row; do
    if fits "$(need_mb "$row")"; then printf '%s\n' "$row"; fi
  done
}
may_take() { # $1 = a line: may `make start` take it by itself on this kind of machine?
  case " $(field "$1" roles) " in *" architect "*) ;; *) return 1 ;; esac
  case "$(field "$1" auto)" in both | "$KIND") return 0 ;; *) return 1 ;; esac
}
strongest() { # -> BEST (a line), NEXT (the next stronger one, which does not fit). After machine
  local row found=""
  BEST="$(model_row "$MODEL")" NEXT=""
  # on the processor each step up is slower still, and what was not measured says nothing:
  # there the shipped default stays
  case "$KIND" in processor | elsewhere) return 0 ;; esac
  while IFS= read -r row; do
    if [ -n "$row" ] && may_take "$row"; then found="$row"; fi
  done <<< "$(fitting)"
  [ -z "$found" ] || BEST="$found"
  NEXT="$(catalog_rows | awk -F '\t' '{ print $9 "\t" $0 }' | sort -n | cut -f 2- | while IFS= read -r row; do
    if [ "$(field "$row" strength)" -gt "$(field "$BEST" strength)" ] && may_take "$row" \
      && [ "$(need_mb "$row")" -gt "$ROOM" ]; then printf '%s\n' "$row"; break; fi
  done)"
}
gb() { awk -v b="$1" 'BEGIN { printf "%.1f", b / 1e9 }'; }

CHOSEN_FOR="$LOCAL/chosen-for" # "<machine> <tag>": what `make start` chose by itself, and where
machine_key() { # the machine the model runs on, as the settings name it
  case "$(chosen MODEL_SERVER)" in host) echo "host=$(ollama_url)" ;; *) mode_key "$(chosen MODEL_SERVER)" ;; esac
}
forget_choice() { # it was made for another machine than the settings name now
  local key tag name
  [ -s "$CHOSEN_FOR" ] && [ -n "$(chosen MODEL_SERVER)" ] || return 0
  read -r key tag < "$CHOSEN_FOR"
  [ "$key" != "$(machine_key)" ] || return 0
  rm -f "$CHOSEN_FOR"
  ours AIDER_MODEL && [ "$(env_value AIDER_MODEL)" = "ollama/$tag" ] || return 0
  say "$tag was chosen for another machine: choosing anew"
  for name in AIDER_MODEL MODEL_PROFILES OLLAMA_CONTEXT_LENGTH; do
    if in_env_file "$name" && ours "$name"; then drop_setting "$name"; fi
  done
}

# --- a model that is not in the catalogue ---------------------------------------------------
outside() { # curl to an outside source as a build asks it: FETCH_PROXY and FETCH_CA, or directly
  local proxy ca
  proxy="$(chosen FETCH_PROXY)" ca="$(chosen FETCH_CA)"
  case "$proxy" in *@*) die "FETCH_PROXY has a user or a password in it: none is taken" ;; esac # it would show in process lists
  if [ -n "$proxy" ]; then set -- -x "$proxy" "$@"; fi
  if [ -n "$ca" ]; then set -- --cacert "$ca" "$@"; fi
  env -u HTTPS_PROXY -u https_proxy -u HTTP_PROXY -u http_proxy -u ALL_PROXY -u all_proxy curl -sSfL -m 60 "$@"
}
registry_of() { # $1 = a tag -> REGISTRY_AT (https://host/v2/owner/model), REGISTRY_TAG
  local name="${1%:*}" tag="${1##*:}" host=registry.ollama.ai
  case "$1" in *:*) ;; *) name="$1" tag=latest ;; esac
  case "$name" in
    *.*/*/*) host="${name%%/*}" name="${name#*/}" ;; # hf.co/owner/model
    */*) ;;
    *) name="library/$name" ;;
  esac
  REGISTRY_AT="https://$host/v2/$name" REGISTRY_TAG="$tag"
}
weights() { # stdin: a manifest: bytes of all that is loaded, a model that sees has two parts
  tr '{}' '\n\n' | grep -E 'application/vnd.ollama.image.(model|projector|adapter)"' \
    | sed -n 's/.*"size":\([0-9]*\).*/\1/p' | awk '{ s += $1 } END { printf "%.0f", s }'
}
layer() { # stdin: a manifest, $1 = model | params | license: "digest size" of that layer
  tr '{}' '\n\n' | grep "application/vnd.ollama.image.$1\"" | head -1 \
    | sed -n 's/.*"digest":"\(sha256:[0-9a-f]*\)".*/\1 &/p' | sed 's/^\([^ ]*\) .*"size":\([0-9]*\).*/\1 \2/'
}
gguf_header() { # stdin: the first bytes of a GGUF file: "key value" of what its size here
  # depends on. The keys that matter stand before the tokenizer's long lists
  od -An -v -tu1 | awk '
    { for (i = 1; i <= NF; i++) b[n++] = $i }
    function u32(p) { return b[p] + 256 * (b[p+1] + 256 * (b[p+2] + 256 * b[p+3])) }
    function u64(p) { return u32(p) + 4294967296 * u32(p + 4) }
    function text(p, len,   s, i) { if (len > 65536 || p + len > n) return "";  for (i = 0; i < len; i++) s = s sprintf("%c", b[p+i]); return s }
    END {
      if (text(0, 4) != "GGUF") exit 1
      split("1 1 2 2 4 4 4 1 0 0 8 8 8", w, " ") # bytes of the types 0 to 12
      keys = u64(16); p = 24
      for (k = 0; k < keys && p < n; k++) {
        len = u64(p); key = text(p + 8, len); p += 8 + len
        type = u32(p); p += 4
        if (key ~ /^tokenizer/) break
        if (type == 8) { len = u64(p); value = text(p + 8, len); p += 8 + len }
        else if (type == 9) {
          type = u32(p); count = u64(p + 4); p += 12; value = "list"
          if (type == 8) for (j = 0; j < count && p < n; j++) p += 8 + u64(p)
          else p += count * w[type + 1]
        } else {
          value = (w[type + 1] == 8) ? u64(p) : (w[type + 1] == 4) ? u32(p) : (w[type + 1] == 2) ? b[p] + 256 * b[p+1] : b[p]
          p += w[type + 1]
        }
        if (p <= n && type != 6 && type != 12) print key, value
      }
    }'
}
sums() { # stdin: gguf_header's lines, $1 = bytes of the weights, $2 = window: "<MiB it needs>
  # <MiB for 1024 tokens more> <its context>". Weights + what the window holds + the state of
  # its recurrent layers + working memory + 1 GiB the server keeps free; llama.cpp's own sizes
  awk -v bytes="$1" -v window="$2" '
    { v[$1] = $2 }
    function up(x) { return x == int(x) ? x : int(x) + 1 }
    END {
      a = v["general.architecture"]
      # a model that sees has a second set of these, <architecture>.vision.attention.…
      layers = v[a ".block_count"]; heads = v[a ".attention.head_count"]
      if (!layers || !heads) exit 1
      kv = ((a ".attention.head_count_kv") in v && v[a ".attention.head_count_kv"] != "list") ? v[a ".attention.head_count_kv"] : heads
      each = v[a ".embedding_length"] / heads
      key = v[a ".attention.key_length"] ? v[a ".attention.key_length"] : each
      value = v[a ".attention.value_length"] ? v[a ".attention.value_length"] : each
      every = v[a ".full_attention_interval"]; full = every ? int(layers / every) : layers
      per = full * kv * (key + value) * 2 * 1024 / 1048576
      state = every ? (layers - full) * 4 * ((v[a ".ssm.conv_kernel"] - 1) * (v[a ".ssm.inner_size"] + 2 * v[a ".ssm.group_count"] * v[a ".ssm.state_size"]) + v[a ".ssm.state_size"] * v[a ".ssm.inner_size"]) / 1048576 : 0
      print up(bytes / 1048576 + per * window / 1024 + state + (window > 32768 ? 2048 : 768) + 1024), up(per), v[a ".context_length"]
    }'
}

# --- what the engine is told of a model ------------------------------------------------------
profile_of() { # $1 = a line: what the agents give their engine for it, or nothing. Ornith's
  # is in agent/sandbox.py, as it was
  local tag said="" one
  tag="$(field "$1" tag)"
  case "$tag" in *[Oo]rnith*) return ;; esac
  for one in temperature top_p top_k edit_format editor_edit_format reasoning_tag; do
    said="$said|$(field "$1" "$one")"
  done
  echo "ollama/$tag$said" # also with nothing said: then the one window reaches it
}
profiles() { # MODEL_PROFILES: of the models that write code here
  local role row one said="" all=""
  for role in architect editor; do
    served_here "$role" || continue
    row="$(model_row "$(model_now "$role")")"
    [ -n "$row" ] || continue
    one="$(profile_of "$row")"
    case ";$all;" in *";$one;"*) continue ;; esac
    all="$all;$one"
  done
  said="${all#;}"
  if in_env_file MODEL_PROFILES && ! ours MODEL_PROFILES; then
    say "MODEL_PROFILES in deploy/.env is your own and stays${said:+; the catalogue has: $said}"
    return
  fi
  if [ -n "$said" ]; then put_setting MODEL_PROFILES "'$said'"
  elif in_env_file MODEL_PROFILES; then drop_setting MODEL_PROFILES; fi
}
