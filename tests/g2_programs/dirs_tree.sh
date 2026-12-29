#!/bin/sh
# dirs_tree.sh TREE: the tree probed by test_analyzer_dirs (also made by devtools/record_dirs.py)
set -e
T=$1
mkdir -p "$T" && chmod 755 "$T"
cd "$T"
echo x > file
mkdir dir; mkdir -p sub/deep; echo x > dir/inner
ln -s file flink; ln -s dir dlink; ln -s sub/deep deeplink; ln -s . selfdir
ln -s nowhere dangling; ln -s loop2 loop1; ln -s loop1 loop2
mkdir noperm; echo x > noperm/x
mkdir "with space"; mkdir "été"; mkdir .hidden
chmod -R 755 dir sub "with space" "été" .hidden
chmod 0 noperm
