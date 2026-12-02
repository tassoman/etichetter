#!/usr/bin/env bash
set -euo pipefail

DRY_RUN=false
MODE="hybrid"
INPUT_IMAGE=""

# Parse arguments
while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        --crisp)
            MODE="crisp"
            shift
            ;;
        --photo)
            MODE="photo"
            shift
            ;;
        -h|--help)
            echo "Usage: $0 [--dry-run] [--crisp|--photo] <image.png>"
            echo "  (default)  Hybrid: crisp blacks/whites + clean micro-halftone mid-tones"
            echo "  --crisp    Pure threshold (best for barcodes, QR codes, text only)"
            echo "  --photo    Smooth Floyd-Steinberg dithering (best for pure photos)"
            exit 0
            ;;
        *)
            if [ -z "$INPUT_IMAGE" ]; then
                INPUT_IMAGE="$1"
            else
                echo "Error: Unexpected argument '$1'" >&2
                exit 1
            fi
            shift
            ;;
    esac
done

if [ -z "$INPUT_IMAGE" ]; then
    echo "Usage: $0 [--dry-run] [--crisp|--photo] <image.png>" >&2
    exit 1
fi

if [ ! -f "$INPUT_IMAGE" ]; then
    echo "Error: File '$INPUT_IMAGE' not found." >&2
    exit 1
fi

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -f "$DIR/.env" ]; then
    set -a
    source "$DIR/.env"
    set +a
fi

LABEL_SIZE="62"
TARGET_WIDTH="696"

process_image() {
    case "$MODE" in
        crisp)
            magick "$INPUT_IMAGE" \
                -background white -alpha remove -alpha off \
                -resize "${TARGET_WIDTH}x" \
                -colorspace Gray \
                -threshold 70% \
                -type Bilevel png:-
            ;;
        photo)
            magick "$INPUT_IMAGE" \
                -background white -alpha remove -alpha off \
                -resize "${TARGET_WIDTH}x" \
                -colorspace Gray \
                -dither FloydSteinberg -remap pattern:gray50 \
                -type Bilevel png:-
            ;;
        hybrid|*)
            magick "$INPUT_IMAGE" \
                -background white -alpha remove -alpha off \
                -resize "${TARGET_WIDTH}x" \
                -colorspace Gray \
                -level 15%,85% \
                -ordered-dither o4x4 \
                -type Bilevel png:-
            ;;
    esac
}

if [ "$DRY_RUN" = true ]; then
    PREVIEW_FILE="${INPUT_IMAGE%.*}_preview.png"
    process_image > "$PREVIEW_FILE"
    echo "Dry run complete ($MODE mode): saved preview to '$PREVIEW_FILE'"
else
    process_image | "$DIR/bin/brother_ql" print -l "$LABEL_SIZE" -
fi
