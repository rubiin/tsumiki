#!/bin/bash

NOTIFY=true
OCR_LANG="eng"

# --- Parse Flags ---
while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-notify)
            NOTIFY=false
            shift
            ;;
        --lang)
            if [[ $# -lt 2 || -z "${2:-}" ]]; then
                echo "Usage: $0 [--no-notify] [--lang <tesseract_lang>]" >&2
                exit 1
            fi
            OCR_LANG="$2"
            shift 2
            ;;
        *)
            echo "Usage: $0 [--no-notify] [--lang <tesseract_lang>]"
            exit 1
            ;;
    esac
done

# --- Check Dependencies ---
for cmd in grimblast tesseract wl-copy notify-send; do
    if ! command -v "$cmd" &>/dev/null; then
        if [ "$NOTIFY" = true ]; then
            notify-send "OCR Tool" "Missing dependency: $cmd"
        fi
        echo "Missing dependency: $cmd"
        exit 1
    fi
done

# --- Run OCR ---
ocr_text=$(grimblast --freeze save area - | tesseract -l "$OCR_LANG" - - 2>/dev/null || true)

# --- Output / Notification ---
if [[ -n "$ocr_text" ]]; then
    echo -n "$ocr_text" | wl-copy
    if [ "$NOTIFY" = true ]; then
        notify-send -a "Tsumiki" "OCR Success" "Text Copied to Clipboard"
    fi
else
    if [ "$NOTIFY" = true ]; then
        notify-send -a "Tsumiki" "OCR Failed" "No text recognized or operation failed"
    fi
fi
