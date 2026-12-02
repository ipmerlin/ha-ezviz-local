#!/bin/sh
# Build with Debian 12 (or compatible glibc); no vendor headers required.
set -eu
task_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
mkdir -p "$task_root/custom_components/ezviz_local_sdk/bin"
cc -std=c11 -O2 -Wall -Wextra -Werror \
  "$task_root/native/reader.c" -ldl \
  -o "$task_root/custom_components/ezviz_local_sdk/bin/ezviz-sdk-reader"
