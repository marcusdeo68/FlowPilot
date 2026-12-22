#!/bin/bash
# Kernel core_pattern pipe handler: keep the first four cores, note the rest.
mkdir -p /tmp/cores
echo "$(date -u +%T) exe=$1 pid=$2 signal=$3 thread=$4" >> /tmp/cores/index.txt
if [ "$(ls /tmp/cores/*.core 2>/dev/null | wc -l)" -lt 4 ]; then cat > "/tmp/cores/$2.core"; else cat > /dev/null; fi
