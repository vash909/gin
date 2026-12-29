#!/bin/sh
# One native suite for everyday work; --full adds Linux profiles and Valgrind.
set -eu
cd "$(dirname "$0")/.."
host_curl_config=${CURL_CONFIG:-curl-config}
case ${1-} in
    '')
        sh scripts/check-docs.sh
        make CURL_CONFIG="$host_curl_config" check
        python3 tests/test_install.py make
        ;;
    --full)
        sh scripts/bootstrap.sh
        sh scripts/check-docs.sh
        shellcheck scripts/*.sh
        curl_vernum=$("$host_curl_config" --vernum)
        jansson_verhex=$(pkg-config --modversion jansson | python3 -c 'import sys; p=[int(x) for x in sys.stdin.read().strip().split(".")]; print(hex((p[0]<<16)|(p[1]<<8)|(p[2] if len(p)>2 else 0)))')
        cppcheck --force "-DLIBCURL_VERSION_NUM=0x$curl_vernum" "-DJANSSON_VERSION_HEX=$jansson_verhex" \
            --std=c99 --enable=warning,performance,portability --error-exitcode=1 \
            --inline-suppr --suppress=missingIncludeSystem -I include src
        for compiler in gcc clang; do
            make CURL_CONFIG="$host_curl_config" clean
            make CC="$compiler" CURL_CONFIG="$host_curl_config" check
        done
        : "${CURL_CONFIG_MUSL:?Set CURL_CONFIG_MUSL to a genuine musl TLS libcurl curl-config}"
        make CURL_CONFIG="$host_curl_config" clean
        musl_prefix=$(dirname "$(dirname "$CURL_CONFIG_MUSL")")
        GIN_TEST_STATVFS_MUSL=1 make CC=musl-gcc CURL_CONFIG="$CURL_CONFIG_MUSL" \
            JANSSON_CFLAGS="-I$musl_prefix/include" JANSSON_LIBS="-L$musl_prefix/lib -ljansson" LDFLAGS=-static check
        make CURL_CONFIG="$host_curl_config" clean
        bmake CC=cc CURL_CONFIG="$host_curl_config" check-build
        python3 tests/test_make_dependencies.py bmake
        python3 tests/test_install.py bmake
        make CURL_CONFIG="$host_curl_config" clean
        make CC=gcc CURL_CONFIG="$host_curl_config" CFLAGS='-O2 -DNDEBUG' check-unit
        make CURL_CONFIG="$host_curl_config" clean
        make CC=gcc CURL_CONFIG="$host_curl_config" CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -fno-pie' \
            LDFLAGS='-fsanitize=address,undefined -no-pie' check
        make CURL_CONFIG="$host_curl_config" clean
        sh scripts/check-valgrind.sh
        ;;
    *) echo 'Usage: sh scripts/check.sh [--full]' >&2; exit 2 ;;
esac
printf '%s\n' 'All selected local development checks passed.'
