"""Isolated SAM3 text tracking. Emit a white-on-black mask at source resolution."""
import subprocess
import sys

import cv2
import numpy as np
from sam3.model_builder import build_sam3_video_predictor


def track(checkpoint, source, target, label):
    cap = cv2.VideoCapture(source)
    width, height, count, fps = [cap.get(k) for k in (cv2.CAP_PROP_FRAME_WIDTH,
        cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FRAME_COUNT, cv2.CAP_PROP_FPS)]
    cap.release()
    w, h, n = int(width), int(height), int(count)
    if not (24 <= n <= 360 and abs(fps - 24) < .05 and 0 < w*h <= 16777216):
        raise ValueError("Expected a 1-15 second, 24 fps video up to 16 MP")
    predictor = build_sam3_video_predictor(checkpoint_path=checkpoint, gpus_to_use=[0])
    session = predictor.handle_request({"type": "start_session", "resource_path": source})["session_id"]
    indices = set()
    detected = False
    try:
        predictor.handle_request({"type": "add_prompt", "session_id": session, "frame_index": 0, "text": label})
        request = {"type": "propagate_in_video", "session_id": session, "start_frame_index": 0,
                   "propagation_direction": "forward", "max_frame_num_to_track": n}
        with subprocess.Popen(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray",
                               "-s", f"{w}x{h}", "-r", "24", "-i", "-", "-c:v", "libx264",
                               "-crf", "0", "-preset", "veryfast", "-pix_fmt", "yuv420p", target],
                              stdin=subprocess.PIPE) as encoder:
            for result in predictor.handle_stream_request(request):
                index = int(result["frame_index"])
                if index != len(indices) or index >= n:
                    raise ValueError("Unexpected SAM3 frame index")
                masks = result["outputs"]["out_binary_masks"]
                if hasattr(masks, "detach"):
                    masks = masks.detach().cpu().numpy()
                frame = np.any(np.asarray(masks).reshape(-1, h, w), axis=0).astype(np.uint8)
                detected |= bool(frame.any())
                encoder.stdin.write((frame*255).tobytes())
                indices.add(index)
            if len(indices) != n:
                raise ValueError(f"SAM3 propagation incomplete: received {len(indices)} of {n} frames")
            if not detected:
                raise ValueError(f"SAM3_NO_MATCH: No target detected in {n} frames. Try a broader label or a different trim.")
        if encoder.returncode:
            raise RuntimeError("SAM3 mask encoding failed")
    finally:
        predictor.handle_request({"type": "close_session", "session_id": session})


if __name__ == "__main__":
    track(*sys.argv[1:], sys.stdin.read().strip())
