#!/bin/sh
set -eu
base=/target/opt/mango-nas
test ! -e "$base"
mkdir -p "$base"
cp -a /mango/dist/. "$base/"
in-target /bin/sh /opt/mango-nas/installer/provision.sh
