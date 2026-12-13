# Breach analytics agent

Your agent / pipeline goes here.

Rules (keep the accuracy numbers honest):
- Input is ONLY the folder of documents: ..\generator\out_dev\corpus
- Never import anything from the generator, never read ..\generator\out_dev\manifest
- Only the evaluation/scoring code may read the manifest (the answer key)
