#!/bin/sh
echo "RetroTV remove"
python3 /media/fat/Scripts/.config/retrotv/install.py --remove
result=$?
echo "Press Enter to return to the menu."
read -r answer
exit "$result"
