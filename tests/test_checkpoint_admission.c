/* Real checkpoint/root composition with private syscall faults; no server. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "checkpoint.h"
#include "gin_naming.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
static int active, mode, metadata=-1, lockfd, closes, retained[2], publication=-1;
static int test_openat(int dir,const char *name,int flags,...)
{
 mode_t permissions=0;int fd;
 if(flags&O_CREAT){va_list ap;va_start(ap,flags);permissions=(mode_t)va_arg(ap,int);va_end(ap);}
 if(active && !strcmp(name,GIN_CHECKPOINT_FILENAME)) {
  fd=mode==1?dup(lockfd):openat(dir,name,flags,permissions);metadata=fd;return fd;
 }
 fd=openat(dir,name,flags,permissions);if(active&&(flags&O_CREAT))publication=fd;return fd;
}
static int test_stat(int fd,struct stat *st)
{ if(active && fd==metadata && mode==2){errno=EIO;return -1;}return fstat(fd,st); }
static ssize_t test_read(int fd,void *data,size_t size)
{ if(active && fd==metadata && mode==5){errno=EIO;return -1;}return read(fd,data,size); }
static int test_close(int fd)
{
 int result=close(fd);
 if(active && fd==metadata){++closes;if(mode==3||mode==4){errno=EINTR;return -1;}}
 if(active && mode==6 && fd==publication){errno=EINTR;return -1;}
 if(active && mode==5 && fd!=metadata){errno=EINTR;return -1;}
 return result;
}
#define openat test_openat
#define close test_close
#define fstat test_stat
#define read test_read
#include "../src/checkpoint.c"
#undef openat
#undef close
#undef fstat
#undef read
static void lease(const char *binary,const char *path)
{
 pid_t pid=fork();int status;assert(pid>=0);
 if(!pid){execl(binary,binary,"probe",path,(char *)NULL);_exit(127);}
 assert(waitpid(pid,&status,0)==pid && WIFEXITED(status) && WEXITSTATUS(status)==0);
}
int main(int argc,char **argv)
{
 struct gin_root root=GIN_ROOT_INITIALIZER;struct gin_checkpoint *cp=NULL;
 struct gin_checkpoint_progress progress={0,0};
 const struct gin_history_scope scope={"https://fixture.invalid","12345678-1234-1234-1234-123456789abc","net","Peer","#","Self",1,1,GIN_RENDER_QUERY,GIN_RENDER_MODE_PLAIN};
 char path[4096];int output,dir,fd;const char *tmp=getenv("TMPDIR");
 if(argc==3){struct flock l;int rc,e;fd=open(argv[2],O_RDWR|O_NOFOLLOW);assert(fd>=0);memset(&l,0,sizeof(l));l.l_type=F_WRLCK;l.l_whence=SEEK_SET;rc=fcntl(fd,F_SETLK,&l);e=errno;assert(close(fd)==0);return rc<0&&(e==EAGAIN||e==EACCES)?0:1;}
 alarm(10);if(!tmp||!*tmp)tmp=".build";
 assert(snprintf(path,sizeof(path),"%s/checkpoint-admission-XXXXXX",tmp)>0&&mkdtemp(path));
 assert(gin_root_acquire(path,&root)==0&&gin_root_init(&root,"net","Peer","#")==0);
 output=gin_root_output_open(&root,"net","Peer","#");assert(output>=0);
 dir=gin_root_window_open(&root,"net","Peer","#");assert(dir>=0);
 assert(gin_checkpoint_open(&root,&scope,output,&cp,&progress)==GIN_CHECKPOINT_UNKNOWN);
 assert(write(output,"x",1)==1);
 assert(gin_checkpoint_commit(cp,7).code==GIN_CHECKPOINT_OK&&gin_checkpoint_close(&cp)==0);
 lockfd=root.lockfd;
 for(mode=0;mode<=5;mode++) {
  struct gin_checkpoint_open_result opened;struct stat before,after;
  assert(fstat(output,&before)==0);progress.anchor=777;progress.unknown_before=0;
  fd=openat(dir,GIN_CHECKPOINT_FILENAME,O_WRONLY|O_NOFOLLOW);assert(fd>=0);
  assert(pwrite(fd,mode==4?"G":"X",1,0)==1&&close(fd)==0);
  closes=0;metadata=-1;active=1;
  opened=gin_checkpoint_open_named_checked(&root,&scope,output,&cp,&progress,gin_name_prepare);
  active=0;
  assert(!cp && progress.anchor==777 && !progress.unknown_before);
  assert(opened.code==(mode==1?GIN_CHECKPOINT_UNSAFE:(mode==2||mode==4||mode==5)?GIN_CHECKPOINT_IO:GIN_CHECKPOINT_MALFORMED));
  assert(opened.cleanup_failed==(mode!=0));
  assert(closes==((mode==1||mode==2)?0:1));
  assert(fstat(output,&after)==0&&before.st_ino==after.st_ino&&before.st_size==after.st_size);
  {char lockpath[4096];assert(snprintf(lockpath,sizeof(lockpath),"%s/.gin.lock",path)>0);lease(argv[0],lockpath);}
  if(mode==1||mode==2){assert(fcntl(metadata,F_GETFD)>=0);retained[mode-1]=metadata;}
  /* Unproven descriptors are retained until the intentional end of ownership.
   * mode1 is a lock alias; mode2 is proven by test setup only, not production. */
  printf("PASS checked checkpoint admission fault=%d cleanup=%d\n",mode,opened.cleanup_failed);
 }
 {
  struct stat before,after;struct gin_checkpoint_write_result written;
  fd=openat(dir,GIN_CHECKPOINT_FILENAME,O_WRONLY|O_NOFOLLOW);assert(fd>=0&&pwrite(fd,"G",1,0)==1&&close(fd)==0);
  assert(gin_checkpoint_open(&root,&scope,output,&cp,&progress)==GIN_CHECKPOINT_OK);
  assert(fstatat(dir,GIN_CHECKPOINT_FILENAME,&before,AT_SYMLINK_NOFOLLOW)==0);
  assert(write(output,"y",1)==1);mode=6;active=1;
  written=gin_checkpoint_commit(cp,8);active=0;
  assert(written.code==GIN_CHECKPOINT_IO&&!written.published&&written.cleanup_failed);
  assert(fstatat(dir,GIN_CHECKPOINT_FILENAME,&after,AT_SYMLINK_NOFOLLOW)==0&&before.st_ino==after.st_ino&&before.st_size==after.st_size);
  assert(gin_checkpoint_close(&cp)==0);
 }
 assert(close(output)==0&&close(dir)==0&&gin_root_release(&root)==0);
 assert(close(retained[0])==0&&close(retained[1])==0); /* After lease release only. */
 puts("PASS checkpoint alias quarantine preserves root lease");return 0;
}
