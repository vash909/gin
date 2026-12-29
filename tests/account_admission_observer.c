#define _POSIX_C_SOURCE 200809L
/* Real owner composition with explicit private observation/stop/BUSY seams. */
#include "../src/account_owner.h"
#include "gin_input.h"
#include "interactive_login.h"
#include <fcntl.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>
static int diagnostic_fd=-1;
static int query_gate=-1;
static uint64_t gate_notified;
static void operation_record(const char *tag,uint64_t id,int code,int outcome,long status,int attempted)
{
 char bytes[128];int length;
 if(!getenv("GIN_ADMISSION_OPERATIONS"))return;
 length=snprintf(bytes,sizeof(bytes),"%s %llu %d %d %ld %d\n",tag,(unsigned long long)id,code,outcome,status,attempted);
 if(length<0 || (size_t)length>=sizeof(bytes) || write(diagnostic_fd,bytes,(size_t)length)!=length)_exit(94);
}
static struct gin_send_result operation_send(const struct gin_root *root,
 const struct gin_send_settings *settings,const struct gin_credential *credential,
 const struct gin_send_route *route,uint64_t id,const unsigned char *body,size_t length,
 struct gin_http_control *control)
{
 struct gin_send_result r=gin_send_plain_controlled(root,settings,credential,route,id,body,length,control);
 operation_record("S",r.request_id,(int)r.code,(int)r.outcome,r.http_status,r.post_attempted);return r;
}
static struct gin_control_result operation_join(struct gin_root *root,
 const struct gin_send_settings *settings,const struct gin_credential *credential,
 const struct gin_send_route *route,uint64_t id,struct gin_http_control *control)
{
 struct gin_control_result r=gin_control_join_controlled(root,settings,credential,route,id,control);
 operation_record("J",r.operation_id,(int)r.code,(int)r.outcome,r.http_status,r.attempted);return r;
}
static struct gin_control_result operation_part(struct gin_root *root,
 const struct gin_send_settings *settings,const struct gin_credential *credential,
 const struct gin_send_route *route,uint64_t id,struct gin_http_control *control)
{
 struct gin_control_result r=gin_control_part_controlled(root,settings,credential,route,id,control);
 operation_record("P",r.operation_id,(int)r.code,(int)r.outcome,r.http_status,r.attempted);return r;
}
static int operation_query_take(struct gin_account_receive *receiver,struct gin_query_result *out)
{
 int code=gin_account_receive_query_take(receiver,out);
 if(code==1)operation_record("Q",out->operation_id,(int)out->code,(int)out->outcome,0,1);
 return code;
}
static enum gin_query_code operation_query_open(struct gin_account_receive *receiver,
 const struct gin_topology *topology,const char *slug,const char *nick,const char *chantypes,
 enum gin_query_mode mode,uint64_t id,unsigned timeout)
{
 if(query_gate>=0) {
  char byte;ssize_t n=read(query_gate,&byte,1);
  if(n<0 && (errno==EAGAIN || errno==EWOULDBLOCK || errno==EINTR)) {
   if(gate_notified!=id){operation_record("B",id,GIN_QUERY_BUSY,0,0,0);gate_notified=id;}
   return GIN_QUERY_BUSY;
  }
  if(n!=1 || byte!='g')_exit(95);
  query_gate=-1;
 }
 return gin_account_receive_open_query(receiver,topology,slug,nick,chantypes,mode,id,timeout);
}
#define gin_send_plain_controlled operation_send
#define gin_control_join_controlled operation_join
#define gin_control_part_controlled operation_part
#define gin_account_receive_query_take operation_query_take
#define gin_account_receive_open_query operation_query_open
static enum gin_input_result observed_input(struct gin_input *,int,struct gin_record *);
#define gin_input_next observed_input
#define gin_account_owner_run_fifo admission_fifo
#define gin_account_owner_run admission_receive
#include "../src/account_owner.c"
#undef gin_account_owner_run_fifo
#undef gin_account_owner_run
#undef gin_input_next
#undef gin_send_plain_controlled
#undef gin_control_join_controlled
#undef gin_control_part_controlled
#undef gin_account_receive_query_take
#undef gin_account_receive_open_query
static enum gin_input_result observed_input(struct gin_input *input,int fd,struct gin_record *record)
{
 enum gin_input_result code=gin_input_next(input,fd,record);
 if(code==GIN_INPUT_LINE && record->length>=7 && !memcmp(record->data,"/query ",7) &&
    getenv("GIN_ADMISSION_COMMAND_STOP")) (void)raise(SIGTERM);
 return code;
}
static void observed_phase(void *opaque,unsigned phase)
{ if(phase==3) (*(unsigned *)opaque)++; }
struct gin_account_owner_result gin_account_owner_run(const struct gin_account_owner_input *in)
{ return admission_receive(in); }
struct gin_account_fifo_result gin_account_owner_run_fifo(const struct gin_account_owner_input *in)
{
 const struct gin_liveness_settings live={50,5000,1000,30000,0};
 const char *value=getenv("GIN_ADMISSION_STATUS_FD");
 struct gin_account_owner_input copy=*in;struct gin_account_fifo_result result;
 struct stat st;char *end,record[256];long fd;int length;unsigned ready=0;
 if(!value) _exit(91);
 fd=strtol(value,&end,10);
 if(*end || fd<3 || fd>1024 || fstat((int)fd,&st) || !S_ISFIFO(st.st_mode) ||
    st.st_uid!=getuid() || !(fcntl((int)fd,F_GETFL)&O_NONBLOCK)) _exit(92);
 diagnostic_fd=(int)fd;
 {const char *gate=getenv("GIN_ADMISSION_QUERY_GATE_FD");
  if(gate) {
   long value=strtol(gate,&end,10);int flags;
   if(*end || value<3 || value>1024 || fstat((int)value,&st) || !S_ISFIFO(st.st_mode) ||
      st.st_uid!=getuid() || (flags=fcntl((int)value,F_GETFL))<0 || !(flags&O_NONBLOCK))_exit(96);
   query_gate=(int)value;gate_notified=0;
  }
 }
 if(getenv("GIN_ADMISSION_HEARTBEAT_TEST"))copy.liveness=&live;
 copy.phase=observed_phase;copy.phase_context=&ready;
 result=admission_fifo(&copy);
 length=snprintf(record,sizeof(record),"D %d %d %llu %zu %zu %zu %d %d %d %d %d %u %d %d %llu\n",
  (int)result.owner.code,(int)result.owner.admission_phase,
  (unsigned long long)result.owner.inventory_generation,result.owner.new_windows,
  result.owner.ready_windows,result.owner.pending_windows,(int)result.owner.focused,
  result.owner.stopped,result.owner.cleanup_failed,result.owner.quarantined,
  result.owner.inventory_pending,ready,result.has_query_terminal,(int)result.query_terminal.outcome,
  (unsigned long long)result.query_unsubmitted_id);
 if(length<0 || (size_t)length>=sizeof(record) || write((int)fd,record,(size_t)length)!=length) _exit(93);
 operation_record("L",result.owner.lifecycle_changes,(int)result.rejected,(int)result.command,0,0);
 if(result.has_query_submission)operation_record("U",result.query_submission_id,(int)result.query_submission_code,0,0,0);
 return result;
}
/* Memcheck can exceed the CLI's login handshake budget. The instrumented
 * positive profile widens only the two login HTTP deadlines. */
static struct gin_interactive_result observed_login(const struct gin_auth_settings *settings,
 const struct gin_protocol_policy *policy,const char *identifier,struct gin_http_control *control,
 struct gin_credential *credential)
{
 struct gin_auth_settings login_settings=*settings;
 const char *profile=getenv("GIN_ACCOUNT_DYNAMIC_SETUP_PROFILE");
 if(profile && !strcmp(profile,"instrumented-positive")) {
  login_settings.connect_ms=30000L;
  login_settings.total_ms=60000L;
 }
 return gin_interactive_login(&login_settings,policy,identifier,control,credential);
}
#define gin_interactive_login observed_login
#include "../src/account_cli.c"
#undef gin_interactive_login
