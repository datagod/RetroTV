#!/bin/sh
# Rebuild RetroTV's ARMv7 hard-float FM synthesizer and source archive.
set -eu
output=${1:?Usage: build_midi_library.sh OUTPUT_DIRECTORY}
mkdir -p "$output"
output=$(cd "$output" && pwd)
archive=libadlmidi-1.6.2.1.tar.gz
sha=e01aec7b2bc284476eedab77a8b6e177c5beda2bc2f4545166339badfc0464c5
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
if [ -f "$output/$archive" ]; then
    cp "$output/$archive" "$archive"
else
    curl -fL -o "$archive" https://codeload.github.com/Wohlstand/libADLMIDI/tar.gz/refs/tags/v1.6.2.1
fi
printf '%s  %s\n' "$sha" "$archive" | sha256sum -c
tar -xf "$archive"
cross=${ARM_CROSS_PREFIX:-arm-none-linux-gnueabihf-}
cmake -S libADLMIDI-1.6.2.1 -B build \
    -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=armv7 \
    -DCMAKE_C_COMPILER="${cross}gcc" -DCMAKE_CXX_COMPILER="${cross}g++" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_FLAGS="-mcpu=cortex-a9" \
    -DCMAKE_CXX_FLAGS="-mcpu=cortex-a9" \
    -DCMAKE_SHARED_LINKER_FLAGS="-static-libstdc++ -static-libgcc -pthread" \
    -DlibADLMIDI_STATIC=OFF -DlibADLMIDI_SHARED=ON \
    -DUSE_DOSBOX_EMULATOR=ON -DUSE_NUKED_EMULATOR=OFF -DUSE_OPAL_EMULATOR=OFF \
    -DUSE_JAVA_EMULATOR=OFF -DUSE_ESFMU_EMULATOR=OFF -DUSE_MAME_EMULATOR=OFF \
    -DUSE_YMFM_EMULATOR=OFF -DBUILD_NO_GREY_BANKS=ON
cmake --build build --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-4}"
cp build/libADLMIDI.so "$output/libADLMIDI.so"
"${cross}strip" --strip-unneeded "$output/libADLMIDI.so"
cp "$archive" "$output/$archive"
