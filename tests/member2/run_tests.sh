#!/bin/sh
#
# run_tests.sh - member 2 test suite (runs on the dev machine or on the Pi)
#
#   ./tests/member2/run_tests.sh            everything
#   ./tests/member2/run_tests.sh --fast     skip the C helper build
#
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"

chmod +x tests/member2/fixtures/fake_dht11_helper 2>/dev/null || true

if [ "$1" != "--fast" ]; then
    echo "== 1/2  C helper: build + decoder self test =="
    make -C board/plugnode/src clean all >/dev/null
    ./board/plugnode/src/dht11_read --selftest
    make -C board/plugnode/src clean >/dev/null
else
    echo "== 1/2  C helper: skipped (--fast) =="
fi

echo
echo "== 2/2  Python unit and integration tests =="
python3 -m unittest discover -s tests/member2 -t tests/member2 -v
