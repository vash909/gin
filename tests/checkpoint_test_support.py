"""Identity fields in the private checkpoint fixtures."""

import os

CHECKPOINT_MAGICS = (b'GINCP\0\0\1', b'GINCP\0\0\2')


def checkpoint_file_id(path, record, metadata):
    if record[:8] == CHECKPOINT_MAGICS[1]:
        return os.statvfs(path).f_fsid
    return metadata.st_dev
