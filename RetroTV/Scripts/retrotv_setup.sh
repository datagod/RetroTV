#!/bin/sh
echo "RetroTV setup"
python3 /media/fat/Scripts/.config/retrotv/install.py --setup
result=$?
if [ "$result" -eq 0 ] && [ -d /media/fat/.rtv-yt ]; then
    echo "Preparing optional YouTube tools"
    python3 /media/fat/Scripts/.config/retrotv/setup_youtube_runtime.py
    result=$?
fi
echo "Press Enter to return to the menu."
read -r answer
exit "$result"
