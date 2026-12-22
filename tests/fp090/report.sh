#!/bin/bash
# Print the tally, the kernel's view and a backtrace of each saved core.
echo "=== tally"; cut -d' ' -f1,2 "$STRESS_LOG" | sort | uniq -c
awk '{for(i=1;i<=NF;i++) if($i ~ /^opens=/){split($i,a,"=");n+=a[2]}} END{print "total form opens:",n}' "$STRESS_LOG"
grep -v '^ok' "$STRESS_LOG"
echo "=== kernel"; sudo dmesg -T | grep -iE 'oom|out of memory|killed process|segfault|trap|general protection' | tail -20
echo "=== memory"; free -m; df -h /dev/shm
echo "=== cores"; sudo cat /tmp/cores/index.txt 2>/dev/null || { echo none; exit 0; }
sudo chmod -R a+rX /tmp/cores
FF=$(ls -d ~/.cache/ms-playwright/firefox-*/firefox | head -1)
file "$FF/libxul.so" | cut -c1-300
for core in /tmp/cores/*.core; do
  echo "=== backtrace $core"
  timeout 200 gdb -batch -nx -ex "set pagination off" -ex "set solib-search-path $FF" \
    -ex "info signal" -ex 'printf "crash reason: "' -ex 'x/s *(char**)&gMozCrashReason' \
    -ex 'p $_siginfo._sifields._sigfault' -ex "bt 45" -ex "info registers rip rsp rax rdi rsi" -ex 'x/12i $rip-24' \
    -ex "info sharedlibrary libxul" "$FF/firefox" "$core" 2>&1 | grep -v "^warning\|^\[New LWP" | cut -c1-400 | head -150
done
