# Face models

From Google's MediaPipe, unchanged, licensed under the Apache License 2.0 (see `LICENSE`).

| File | Original | Source |
|---|---|---|
| `face_detector.tflite` | `blaze_face_full_range.tflite` | https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_full_range/float16/1/blaze_face_full_range.tflite |
| `face_landmarks.tflite` | `face_landmarks_detector.tflite` in `face_landmarker.task` | https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task |
| `face_expression.tflite` | `face_blendshapes.tflite` in the same file | as above |

They run on the computer itself, through OpenCV. They find faces and read whether eyes are open and whether someone is smiling. They don't recognise who anyone is.
