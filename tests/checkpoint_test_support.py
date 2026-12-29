"""Identity fields in the private checkpoint fixtures."""

import os
from ctypes import c_int32, c_ulong

CHECKPOINT_MAGICS = (b'GINCP\0\0\1', b'GINCP\0\0\2')


def checkpoint_file_id(path, record, metadata):
    if record[:8] != CHECKPOINT_MAGICS[1]:
        return metadata.st_dev
    filesystem_id = os.statvfs(path).f_fsid
    if os.environ.get('GIN_TEST_STATVFS_MUSL') == '1':
        # Host Python typically uses glibc and combines both kernel words.
        # musl assigns the first signed word to the unsigned long field.
        return c_ulong(c_int32(filesystem_id).value).value
    return filesystem_id
