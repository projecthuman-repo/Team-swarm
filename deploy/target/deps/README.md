# deploy/target/deps/ — the target image's dependency caches (Q8)

`scripts/target_image.py` (`make target-image TARGET=<checkout>`) writes the
build context of `deploy/Containerfile.target` into a temporary directory,
with one directory per lockfile of the target repository at this same path:

    deploy/target/deps/<sha256 of the lockfile>/kind        npm | pnpm | yarn | uv | pip
    deploy/target/deps/<sha256>/<the lockfile and its manifest>

In this repository the directory holds only this note; nothing is built from it.
