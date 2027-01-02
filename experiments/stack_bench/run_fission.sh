#!/bin/zsh
# Baseline: stem-fission v1-Small through the repo's own .venv.
cd "$(dirname "$0")/../.."
export PYTORCH_ENABLE_MPS_FALLBACK=1
for s in "$@"; do
  o=data/_bench/$s/fission_small; [[ -e $o/_run.json ]] && continue
  tmp=$(mktemp -d); ffmpeg -v error -y -i data/_bench/$s/mix.flac -c:a pcm_s24le $tmp/mix.wav
  t0=$EPOCHREALTIME; [[ -z $t0 ]] && zmodload zsh/datetime && t0=$EPOCHREALTIME
  .venv/bin/stem-fission $tmp/mix.wav --model v1-Small --device mps --weights-dir weights --output-dir $tmp/out || exit 1
  el=$((EPOCHREALTIME-t0)); mkdir -p $o
  for w in $tmp/out/mix/*.wav; do ffmpeg -v error -y -i $w -af volume=0.5 -ar 44100 -c:a flac -sample_fmt s32 $o/${w:t:r}.flac; done
  echo "{\"model\":\"stem-fission v1-Small\",\"seconds\":$el}" > $o/_run.json
  echo "DONE fission_small $s ${el}s"
done
