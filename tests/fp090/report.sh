#!/bin/bash
# Print the tally, the kernel's view and a backtrace of each saved core.
echo "=== tally"; cut -d' ' -f1,2 "$STRESS_LOG" | sort | uniq -c
awk '{for(i=1;i<=NF;i++) if($i ~ /^opens=/){split($i,a,"=");n+=a[2]}} END{print "total form opens:",n}' "$STRESS_LOG"
grep -v '^ok' "$STRESS_LOG"
grep -hiE "panicked|MOZ_CRASH|Hit MOZ|thread .* panicked|redirecting call to abort" /tmp/pytest.out /tmp/firefox.err 2>/dev/null | sort | uniq -c | sort -rn | cut -c1-400 | head
echo "=== kernel"; sudo dmesg -T | grep -iE 'oom|out of memory|killed process|segfault|trap|general protection' | tail -4
echo "=== memory"; free -m; df -h /dev/shm
echo "=== cores"; sudo test -f /tmp/cores/index.txt && sudo wc -l /tmp/cores/index.txt || { echo none; exit 0; }
sudo chmod -R a+rX /tmp/cores
FF=$(ls -d ~/.cache/ms-playwright/firefox-*/firefox | head -1)
file "$FF/libxul.so" | cut -c1-300
for core in $(ls /tmp/cores/*.core | head -${CORES:-1}); do
  echo "=== backtrace $core"
  echo "--- text the process itself wrote (file-backed read-only data is not in a core)"
  strings -n 14 "$core" | grep -iE "pseudo-element|panicked at|servo/components|called .(Option|Result)|already (mutably )?borrowed|MOZ_RELEASE_ASSERT|index out of bounds" | sort | uniq -c | sort -rn | cut -c1-300 | head -25
  timeout 200 gdb -batch -nx -ex "set pagination off" -ex "set solib-search-path $FF" \
    -ex 'printf "crash reason: "' -ex 'x/s *(char**)&gMozCrashReason' \
    -ex 'p $_siginfo._sifields._sigfault' -ex "bt 40" -ex "info registers rip rsp rax rdi rsi" -ex 'x/12i $rip-24' \
    -ex "info sharedlibrary libxul" "$FF/firefox" "$core" 2>&1 | grep -v "^warning\|^\[New LWP" | cut -c1-400 | head -150
done
