#!/bin/bash
# A Matrix server for the tests: tuwunel in a container, on 127.0.0.1 only, without federation and without limits on logins. Its data dies with it.
# Usage: tests/server.sh start | stop | logs
set -euo pipefail

name=matrix-client-tests
port=${MATRIX_TEST_PORT:-18008}
image=ghcr.io/matrix-construct/tuwunel@sha256:9ac3ccee50b52add5a5b735cf561b2947b05b8de98faa329dfc1f876431a62fd

case ${1:-} in
  start)
    docker run --detach --name $name --memory 512m --memory-swap 512m --publish 127.0.0.1:"$port":8008 \
      --env TUWUNEL_SERVER_NAME=chat.test --env TUWUNEL_DATABASE_PATH=/data --env TUWUNEL_ADDRESS=0.0.0.0 \
      --env TUWUNEL_PORT=8008 --env TUWUNEL_ALLOW_FEDERATION=false --env TUWUNEL_TRUSTED_SERVERS='[]' \
      --env TUWUNEL_ALLOW_REGISTRATION=true --env TUWUNEL_REGISTRATION_TOKEN=made-up-token \
      --env TUWUNEL_LOG=error \
      $image --option rate_limiting.login.account.per_second=0.0 --option rate_limiting.login.address.per_second=0.0 > /dev/null
    for _ in $(seq 60); do
      curl --noproxy '*' -fs "http://127.0.0.1:$port/_matrix/client/versions" > /dev/null && exit 0
      sleep 0.5
    done
    echo "the server does not answer" >&2
    docker logs $name >&2
    exit 1
    ;;
  stop) docker rm --force --volumes $name > /dev/null ;;
  logs) docker logs $name ;;
  *)
    echo "usage: tests/server.sh start | stop | logs" >&2
    exit 2
    ;;
esac
