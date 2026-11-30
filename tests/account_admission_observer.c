#define _POSIX_C_SOURCE 200809L
/* Real owner composition; only policy/returned-state observation differs. */
#include "../src/account_owner.h"
#include "gin_input.h"
#include "gin_session.h"
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>
static enum gin_input_result observed_input(struct gin_input *,int,struct gin_record *);
#define gin_input_next observed_input
#define gin_account_owner_run_fifo admission_fifo
#define gin_account_owner_run admission_receive
#include "../src/account_owner.c"
#undef gin_account_owner_run_fifo
#undef gin_account_owner_run
#undef gin_input_next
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
 return result;
}
/* Explicit private positive setup profile: Memcheck can exceed the account
 * CLI's 1500ms handshake budget before the first HTTP request. Keep real TLS,
 * identity, transport and owner deadlines; change only per-request/join caps.
 * Ordinary observer runs retain all production CLI timeouts. */
static long setup_budget(long ordinary,long instrumented)
{
 const char *profile=getenv("GIN_ACCOUNT_DYNAMIC_SETUP_PROFILE");
 return profile&&!strcmp(profile,"instrumented-positive")?instrumented:ordinary;
}
#undef GIN_SESSION_CONNECT_MS
#undef GIN_SESSION_TOTAL_MS
#undef GIN_SESSION_JOIN_MS
#define GIN_SESSION_CONNECT_MS setup_budget(1500L,30000L)
#define GIN_SESSION_TOTAL_MS setup_budget(3000L,60000L)
#define GIN_SESSION_JOIN_MS setup_budget(3000L,30000L)
#include "../src/account_cli.c"
