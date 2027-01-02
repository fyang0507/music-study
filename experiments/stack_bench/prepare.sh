#!/bin/zsh
# Make 44.1 kHz stereo inputs for every model, so that all stems line up sample for sample.
set -e
cd "$(dirname "$0")/../.."
typeset -A songs=(dashi '大石碎胸口' nide '你的城市' chuang '床' dingxi '定西')
for slug name in ${(kv)songs}; do
  mkdir -p data/_bench/$slug
  src=(data/\(*${name}.flac)
  ffmpeg -v error -y -i "$src[1]" -map 0:a:0 -ar 44100 -ac 2 -c:a flac -sample_fmt s32 data/_bench/$slug/mix.flac
done
