"""The marker an encrypted file starts with, shared by the batch files (rcm.batch.storage) and privacy exports."""

MAGIC = b"TQENC1\n"  # an encrypted file starts with this; xlsx starts with "PK" and a CSV with its header
