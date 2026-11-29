/* Checked traversal preserves primary errno and independent cleanup taint. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "fs_private.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int active, closes, stats, mode;
static int fault_close(int fd)
{ int rc=close(fd);if(active){closes++;errno=EINTR;return -1;}return rc; }
static int fault_stat(int fd,struct stat *st)
{int rc=fstat(fd,st);if(active&&++stats==3&&mode==2&&rc==0)st->st_mode|=0022;return rc;}
#define close fault_close
#define fstat fault_stat
#include "../src/fs.c"
#undef close
#undef fstat
int main(void)
{
 struct gin_root root=GIN_ROOT_INITIALIZER;struct gin_fs_open_result r;
 char path[4096];const char *tmp=getenv("TMPDIR");int output;struct stat before,after;
 if(!tmp||!*tmp)tmp=".build";
 assert(snprintf(path,sizeof(path),"%s/window-close-XXXXXX",tmp)>0&&mkdtemp(path));
 assert(gin_root_acquire(path,&root)==0&&gin_root_init(&root,"net","Peer","#")==0);
 output=gin_root_output_open(&root,"net","Peer","#");assert(output>=0&&fstat(output,&before)==0);
 for(mode=0;mode<=2;mode++){
  closes=stats=0;active=1;
  r=gin_root_window_open_checked_named(&root,"net",mode==0?"Missing":"Peer","#",gin_name_prepare);
  active=0;
  assert(r.fd==-1&&r.cleanup_failed);
  assert(r.error==(mode==0?ENOENT:mode==1?EINTR:EPERM));
  assert(closes==(mode==0?1:2));
  assert(fstat(output,&after)==0&&before.st_ino==after.st_ino&&before.st_size==after.st_size);
 }
 assert(close(output)==0&&gin_root_release(&root)==0);
 puts("PASS checked traversal: missing window, failed publication and unsafe directory; nested close accounting");return 0;
}
