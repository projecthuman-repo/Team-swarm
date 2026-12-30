# deploy/target/tools/ — what a target image fetches beside the caches (PHC-fit round, D1)

`scripts/target_image.py` writes the build context of `deploy/Containerfile.target` into a
temporary directory; for a profile whose `[toolchain]` names tools, this path then holds

    deploy/target/tools/tools.json       the tools: version, files, checksums, commands
    deploy/target/tools/place_tools.py   the program that fetches and compares them
    deploy/target/tools/pypi/<name>.txt  the hash-locked set of a tool from PyPI
    deploy/target/tools/npm/<name>/      package.json, its lockfile and its commands

In this repository the directory holds only this note; nothing is built from it.
