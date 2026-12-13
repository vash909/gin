/* Deterministic owner-boundary seams; real topology, registry, resource/output,
 * checkpoint and recovery components. No authentication/real transport claim. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "account_history_one.h"
#include "account_history_handoff.h"
#include "account_sinks_hot.h"
#include "history_values.h"
#include "connect_values.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
enum scenario { NORMAL, STOP_BEFORE, STOP_HTTP, STOP_FIRST, STOP_LAST,
 CLOCK_FAIL, CLOCK_BACK, WALL_FAIL, EXPIRED, HTTP_EXPIRED, PAGES_FULL,
 OLD_OUTPUT, SELECTED_OUTPUT, OLD_DUP, OLD_CONFLICT, REST_OVERLAP,
 REST_CONFLICT, LIVE_HIGH, PENDING, PENDING_BEFORE, OUTPUT_PARTIAL, OUTPUT_PUBLISHED, CLEANUP, QUARANTINE, ENCRYPTED, TRANSPORT };
struct queued { struct gin_account_destination dest; struct gin_history_page *page; int pending; };
struct gin_account_receive { struct gin_account_identity identity; };
struct gin_account_dispatch { int pending; };
struct fixture {
 char root_path[4096];
 enum scenario mode; uint64_t now; unsigned clocks,fetches,selected_appends,old_appends;
 int http_entered,stopped;
 struct gin_credential credential;struct gin_auth_settings http;struct gin_protocol_policy policy;
 struct gin_root root;struct gin_account_receive receive;struct gin_account_dispatch dispatch;
 struct gin_topology *base,*cold,*proposal;struct gin_account_plan *plan;
 struct gin_account_registry *registry;struct gin_account_registry_scope scope;
 struct gin_account_sinks *sinks;struct gin_account_output *output;
 struct gin_account_history_one_input input;struct gin_http_control stop;
 struct gin_connect_topic_status source[64];char topics[64][GIN_WS_TOPIC_CAP];
 struct queued queue[8];size_t head,tail;struct gin_live_view marker;
};
static struct fixture *current;
static int one_clock(clockid_t which,struct timespec *ts)
{
 uint64_t now=current->now;current->clocks++;
 if(current->mode==CLOCK_FAIL || (current->mode==WALL_FAIL&&which==CLOCK_REALTIME)){errno=EIO;return -1;}
 if(current->mode==CLOCK_BACK&&current->clocks>1)now--;
 ts->tv_sec=(time_t)(now/1000);ts->tv_nsec=(long)(now%1000)*1000000L;return 0;
}
static struct gin_account_history_output_result selected_append(struct gin_account_output *o,
 const struct gin_account_destination *d,const struct gin_history_page *p,size_t i,int64_t anchor)
{
 struct gin_account_history_output_result r;current->selected_appends++;
 if(current->mode==OUTPUT_PARTIAL){
  struct gin_render_record *record=NULL;struct gin_phoenix_view bytes;ssize_t wrote;
  assert(gin_history_render(p,i,&record)==GIN_RENDER_OK);bytes=gin_render_record_bytes(record);
  wrote=write(gin_account_sinks_window_output(current->sinks,1),bytes.data,bytes.length/2);
  assert(wrote>0);gin_render_record_free(record);memset(&r,0,sizeof(r));
  r.history=GIN_HISTORY_OK;r.output.code=GIN_CHECKPOINT_IO;r.output.appended=(size_t)wrote;
  r.output.checkpoint.code=GIN_CHECKPOINT_INVALID;return r;
 }
 r=gin_account_output_append_history(o,d,p,i,anchor);
 if(current->mode==OUTPUT_PUBLISHED&&r.output.code==GIN_CHECKPOINT_OK){
  /* Typed post-publication failure seam. Real fsync-before/after-rename faults
   * are qualified independently by test_checkpoint_fault. */
  r.output.code=GIN_CHECKPOINT_IO;r.output.checkpoint.code=GIN_CHECKPOINT_IO;
 }
 return r;
}
#define clock_gettime one_clock
#define gin_account_output_append_history selected_append
#include "../src/account_history_one.c"
#undef clock_gettime
#undef gin_account_output_append_history
const struct gin_account_identity *gin_account_receive_identity(const struct gin_account_receive *r)
{return r?&r->identity:NULL;}
enum gin_connect_state gin_account_receive_state(const struct gin_account_receive *r)
{(void)r;return GIN_CONNECT_READY;}
uint64_t gin_account_receive_epoch(const struct gin_account_receive *r){(void)r;return 1;}
const struct gin_connect_topic_status *gin_account_receive_source(const struct gin_account_receive *r,size_t i)
{(void)r;return i<gin_account_registry_source_count(current->registry)?&current->source[i]:NULL;}
const struct gin_live_view *gin_account_receive_peek(const struct gin_account_receive *r)
{(void)r;return current->head<current->tail?&current->marker:NULL;}
enum gin_connect_code gin_account_receive_service(struct gin_account_receive *r,unsigned wait,int64_t now)
{(void)r;(void)wait;(void)now;return current->mode==TRANSPORT?GIN_CONNECT_TRANSPORT:GIN_CONNECT_OK;}
int gin_account_receive_drained(const struct gin_account_receive *r)
{(void)r;return current->head==current->tail;}
enum gin_connect_code gin_account_receive_http_wait_budget(struct gin_account_receive *r,unsigned *wait)
{(void)r;(void)wait;return GIN_CONNECT_OK;}
int gin_account_receive_cleanup_failed(const struct gin_account_receive *r){(void)r;return current->mode==CLEANUP;}
int gin_account_receive_quarantined(const struct gin_account_receive *r){(void)r;return current->mode==QUARANTINE;}
struct gin_account_dispatch_hot_result gin_account_dispatch_hot_status(const struct gin_account_dispatch *d,
 const struct gin_account_receive *r,const struct gin_account_registry *registry,
 const struct gin_account_registry_scope *scope,uint64_t gen,size_t index)
{
 struct gin_account_dispatch_hot_result out={GIN_SESSION_OK,gen,d->pending,1};
 (void)r;(void)scope;(void)index;
 if(gen!=gin_account_registry_generation(registry))out.code=GIN_SESSION_INVALID;
 return out;
}
const struct gin_topology *gin_account_dispatch_hot_topology(const struct gin_account_dispatch *d)
{(void)d;return current->proposal;}
enum gin_session_code gin_account_dispatch_next_inventory_typed(struct gin_account_dispatch *d,
 struct gin_account_destination *dest,struct gin_render_record **record,
 struct gin_history_page **page,struct gin_account_inventory **pending)
{
 struct queued *q;assert(current->head<current->tail);q=&current->queue[current->head++];
 if(q->pending){d->pending=1;*pending=(struct gin_account_inventory *)(void *)d;return GIN_SESSION_OK;}
 *dest=q->dest;*page=q->page;q->page=NULL;
 assert(gin_history_render(*page,0,record)==GIN_RENDER_OK);return GIN_SESSION_OK;
}
enum gin_session_code gin_account_dispatch_next_inventory_lifecycle(struct gin_account_dispatch *d,
 struct gin_account_destination *dest,struct gin_render_record **record,
 struct gin_history_page **page,struct gin_account_inventory **pending,struct gin_account_window_change *change)
{
 change->window_index=SIZE_MAX;change->state=GIN_ACCOUNT_WINDOW_UNCHANGED;
 return gin_account_dispatch_next_inventory_typed(d,dest,record,page,pending);
}
static int stop_tick(void *opaque,unsigned *wait)
{
 struct fixture *f=opaque;(void)wait;
 f->stopped=f->mode==STOP_BEFORE || (f->mode==STOP_HTTP&&f->http_entered) ||
  (f->mode==STOP_FIRST&&f->selected_appends==1) || (f->mode==STOP_LAST&&f->selected_appends==2);
 return f->stopped;
}
static struct gin_history_scope scope_for(struct fixture *f,size_t window)
{
 struct gin_history_scope s={f->credential.origin,f->credential.subject_id,"one",NULL,"#","Self",1,1,GIN_RENDER_QUERY,GIN_RENDER_MODE_PLAIN};
 s.target=window==0?"Peer":"Aaron";return s;
}
static void queue_row(struct fixture *f,size_t window,int64_t id,const char *body)
{
 struct gin_history_scope scope=scope_for(f,window);struct gin_history_row row={0};
 const struct gin_history_row *rows[]={&row};struct queued *q=&f->queue[f->tail++];
 assert(f->tail<=8);row.id=id;row.server_time=123;row.network="one";row.channel=scope.target;
 row.kind="privmsg";row.sender="sender";row.body=body;row.dm_with=scope.target;row.dm_present=1;
 assert(gin_history_copy_rows(&scope,rows,1,GIN_HISTORY_LIVE,NULL,&q->page)==GIN_HISTORY_OK);
 q->dest.network_index=0;q->dest.window_index=window;q->dest.role=GIN_RENDER_QUERY;
}
struct gin_history_fetch_result gin_history_fetch_controlled(const struct gin_auth_settings *http,
 const struct gin_protocol_policy *policy,const struct gin_credential *credential,
 const struct gin_topology *topology,const struct gin_history_scope *scope,
 const struct gin_history_request *request,struct gin_history_page **out,struct gin_http_control *control)
{
 struct fixture *f=current;struct gin_history_fetch_result result={0};unsigned wait=0;
 struct gin_history_row rows[50];const struct gin_history_row *refs[50];size_t i,n=f->mode==PAGES_FULL?50:2;
 (void)http;(void)policy;(void)credential;(void)topology;
 assert(!strcmp(scope->target,"Aaron")&&request->cursor==GIN_HISTORY_AFTER);
 assert(request->anchor==(f->mode==PAGES_FULL?(int64_t)f->fetches*50:0));
 f->fetches++;f->http_entered=1;
 if(f->mode==HTTP_EXPIRED)f->now+=60000;
 if(f->mode==PENDING){f->queue[f->tail++].pending=1;}
 if(control->tick(control->opaque,&wait)){control->aborted=1;result.code=GIN_HISTORY_TRANSPORT;return result;}
 for(i=0;i<n;i++){
  memset(&rows[i],0,sizeof(rows[i]));rows[i].id=f->mode==PAGES_FULL?request->anchor+(int64_t)i+1:(int64_t)(i+1)*10;
  rows[i].server_time=123;rows[i].network="one";rows[i].channel="Aaron";rows[i].kind="privmsg";
  rows[i].sender="sender";rows[i].body="same";rows[i].dm_with="Aaron";rows[i].dm_present=1;refs[i]=&rows[i];
 }
 result.code=gin_history_copy_rows(scope,refs,n,GIN_HISTORY_REST,request,out);return result;
}
static void open_fixture(struct fixture *f,enum scenario mode)
{
 const char boot[]="{\"networks\":[{\"id\":1,\"slug\":\"one\",\"nick\":\"Self\"}],\"channels\":{\"one\":[]},\"heads\":{}}";
 const char cold[]="{\"kind\":\"query_windows_list\",\"windows\":{\"1\":[{\"network_id\":1,\"target_nick\":\"Peer\",\"opened_at\":\"old\"}]}}";
 const char added[]="{\"kind\":\"query_windows_list\",\"windows\":{\"1\":[{\"network_id\":1,\"target_nick\":\"Peer\",\"opened_at\":\"old\"},{\"network_id\":1,\"target_nick\":\"Aaron\",\"opened_at\":\"new\"}]}}";
 struct gin_account_registry_delta delta;char path[4096];const char *tmp=getenv("TMPDIR");size_t i;
 memset(f,0,sizeof(*f));current=f;f->mode=mode;f->now=100000;f->root.rootfd=f->root.lockfd=-1;
 strcpy(f->credential.origin,"https://fixture.invalid");strcpy(f->credential.subject_id,"12345678-1234-1234-1234-123456789abc");strcpy(f->credential.subject_name,"Alice");strcpy(f->credential.token,"SyntheticBearer");
 f->receive.identity.origin=f->credential.origin;f->receive.identity.subject_id=f->credential.subject_id;f->receive.identity.subject_name=f->credential.subject_name;
 f->scope.origin=f->credential.origin;f->scope.subject_uuid=f->credential.subject_id;f->scope.topic_subject=f->credential.subject_name;f->scope.chantypes="#";f->scope.epoch=1;
 assert(gin_topology_parse_boot((const unsigned char *)boot,strlen(boot),"#",&f->base)==GIN_TOPOLOGY_OK);
 assert(gin_topology_apply_queries(f->base,(const unsigned char *)cold,strlen(cold),&f->cold)==GIN_TOPOLOGY_OK);
 assert(gin_topology_apply_queries(f->base,(const unsigned char *)added,strlen(added),&f->proposal)==GIN_TOPOLOGY_OK);
 assert(gin_account_plan_new(f->cold,"#","Alice",&f->plan)==GIN_ACCOUNT_PLAN_OK);
 assert(gin_account_registry_new(f->cold,&f->scope,&f->registry)==GIN_ACCOUNT_REGISTRY_OK);
 if(!tmp||!*tmp)tmp=".build";
 assert(snprintf(path,sizeof(path),"%s/one-unit-XXXXXX",tmp)>0&&mkdtemp(path));
 strcpy(f->root_path,path);
 assert(gin_root_acquire(path,&f->root)==0);
 assert(gin_account_sinks_new(&f->root,&f->credential,f->plan,"#",&f->sinks).code==GIN_ACCOUNT_SINKS_OK);
 assert(gin_account_output_new(&f->root,f->sinks,f->plan,&f->receive,"#",GIN_RENDER_MODE_PLAIN,&f->output).code==GIN_CHECKPOINT_OK);
 assert(gin_account_sinks_hot_bind(f->sinks,f->registry,&f->scope,0).code==GIN_ACCOUNT_SINKS_HOT_OK);
 assert(gin_account_output_hot_bind(f->output,f->registry,&f->scope,0).code==GIN_CHECKPOINT_OK);
 assert(gin_account_registry_apply(f->registry,f->proposal,&f->scope,&delta)==GIN_ACCOUNT_REGISTRY_OK&&delta.windows_added==1);
 assert(gin_account_sinks_hot_append(f->sinks,&f->scope,1,1).code==GIN_ACCOUNT_SINKS_HOT_OK);
 assert(gin_account_output_hot_append(f->output,&f->scope,1,1).code==GIN_CHECKPOINT_OK);
 for(i=0;i<gin_account_registry_source_count(f->registry);i++){
  size_t len;const struct gin_connect_subscription *sub=gin_account_registry_source_at(f->registry,i);
  assert(gin_ws_topic("Alice",sub->network,sub->target,f->topics[i],sizeof(f->topics[i]),&len)==GIN_WS_VALUE_OK);
  f->source[i].topic=f->topics[i];f->source[i].join_ref="1";f->source[i].state=GIN_CONNECT_TOPIC_JOINED;
 }
 f->http.origin=f->credential.origin;f->http.connect_ms=100;f->http.total_ms=500;f->policy.client_protocol=f->policy.required_server_protocol=36;
 f->stop.tick=stop_tick;f->stop.opaque=f;
 f->input.root=&f->root;f->input.sinks=f->sinks;f->input.plan=f->plan;f->input.receiver=&f->receive;
 f->input.dispatcher=&f->dispatch;f->input.output=f->output;f->input.registry=f->registry;f->input.scope=&f->scope;
 f->input.generation=1;f->input.deadline_ms=mode==EXPIRED?f->now:f->now+5000;
 f->input.new_window_first=1;f->input.new_window_count=1;f->input.window_index=1;
 f->input.http=&f->http;f->input.policy=&f->policy;f->input.credential=&f->credential;f->input.encryption=GIN_RENDER_MODE_PLAIN;f->input.stop=&f->stop;
}
static void close_fixture(struct fixture *f)
{
 size_t i;for(i=f->head;i<f->tail;i++)gin_history_page_free(f->queue[i].page);
 assert(gin_account_output_close(&f->output)==0&&gin_account_sinks_close(f->sinks)==0&&gin_root_release(&f->root)==0);
 gin_account_registry_free(f->registry);gin_account_plan_free(f->plan);gin_topology_free(f->proposal);gin_topology_free(f->cold);gin_topology_free(f->base);
}
static const char *executable;
static void lease(const char *path)
{
 pid_t pid=fork();int status;assert(pid>=0);
 if(!pid){execl(executable,executable,"--lease-probe",path,(char *)NULL);_exit(127);}
 assert(waitpid(pid,&status,0)==pid&&WIFEXITED(status)&&WEXITSTATUS(status)==0);
}
static void run(enum scenario mode)
{
 struct fixture f;struct gin_account_history_one_result result;struct gin_checkpoint_progress progress;
 const struct gin_account_destination selected={0,1,GIN_RENDER_QUERY,0};
 struct stat before,after;char old_bytes[512],kept[512];ssize_t old_length=0;int oldfd=-1,oldflags=0;off_t offset=0;
 int output_fault=mode==OLD_OUTPUT||mode==SELECTED_OUTPUT||mode==OUTPUT_PARTIAL||mode==OUTPUT_PUBLISHED;
 open_fixture(&f,mode);
 if(output_fault){
  struct gin_render_record *record=NULL;struct gin_history_page *page=NULL;struct gin_account_inventory *pending=NULL;
  struct gin_account_destination dest;int readfd;
  queue_row(&f,0,7,"preserved-prefix");
  assert(gin_account_dispatch_next_inventory_typed(&f.dispatch,&dest,&record,&page,&pending)==GIN_SESSION_OK);
  assert(gin_account_output_append(f.output,&dest,record,0).code==GIN_CHECKPOINT_OK);
  gin_render_record_free(record);gin_history_page_free(page);
  oldfd=gin_account_sinks_window_output(f.sinks,0);assert(fstat(oldfd,&before)==0);
  oldflags=fcntl(oldfd,F_GETFL);offset=lseek(oldfd,0,SEEK_CUR);
  readfd=openat(f.root.rootfd,"one/@peer/out",O_RDONLY|O_NOFOLLOW);assert(readfd>=0);
  old_length=read(readfd,old_bytes,sizeof(old_bytes));assert(old_length>0&&close(readfd)==0);lease(f.root_path);
 }
 if(mode==ENCRYPTED)f.input.encryption=GIN_RENDER_MODE_ENCRYPTED;
 if(mode==PENDING_BEFORE)f.queue[f.tail++].pending=1;
 if(mode==OLD_OUTPUT||mode==OLD_DUP||mode==OLD_CONFLICT){queue_row(&f,0,103,"old");if(mode==OLD_DUP||mode==OLD_CONFLICT)queue_row(&f,0,103,mode==OLD_DUP?"old":"changed");}
 if(mode==REST_OVERLAP||mode==REST_CONFLICT||mode==LIVE_HIGH)queue_row(&f,1,mode==LIVE_HIGH?999:10,mode==REST_CONFLICT?"changed":"same");
 if(mode==OLD_OUTPUT)assert(fchmod(gin_account_sinks_window_output(f.sinks,0),0644)==0);
 if(mode==SELECTED_OUTPUT)assert(fchmod(gin_account_sinks_window_output(f.sinks,1),0644)==0);
 result=gin_account_history_one(&f.input);
 if(mode==NORMAL||mode==OLD_DUP||mode==REST_OVERLAP||mode==LIVE_HIGH){
  assert(result.code==GIN_HISTORY_OK&&result.drained&&!result.incomplete&&result.retained&&result.generation==1);
  assert(result.appended==(mode==LIVE_HIGH?3u:2u));
  assert(result.old_appended==(mode==OLD_DUP?1u:0u));
  assert(gin_history_recovery_status(result.retained).fetch_after==20);
 }else{
  struct gin_account_history_handoff *invalid=NULL;
  assert(result.incomplete&&!result.retained&&!result.generation);
  assert(gin_account_history_handoff_take(&result,1,&invalid)==GIN_HISTORY_INVALID&&!invalid);
  if(mode!=CLEANUP&&mode!=QUARANTINE)assert(!result.drained);
  if(mode==OLD_CONFLICT||mode==REST_CONFLICT)assert(result.code==GIN_HISTORY_CONFLICT);
  if(mode==EXPIRED||mode==HTTP_EXPIRED)assert(result.code==GIN_HISTORY_DEADLINE);
  if(mode==CLOCK_FAIL||mode==CLOCK_BACK||mode==WALL_FAIL)assert(result.code==GIN_HISTORY_INVALID);
  if(mode==ENCRYPTED)assert(result.code==GIN_HISTORY_UNSUPPORTED&&!f.fetches);
  if(mode==PAGES_FULL)assert(result.code==GIN_HISTORY_LIMIT&&result.pages==16&&f.fetches==16&&!result.appended);
  if(mode==PENDING||mode==PENDING_BEFORE)assert(result.code==GIN_HISTORY_STALE&&result.pending==(struct gin_account_inventory *)(void *)&f.dispatch&&f.dispatch.pending&&gin_account_registry_generation(f.registry)==1);
  if(mode==OLD_OUTPUT||mode==SELECTED_OUTPUT||mode==OUTPUT_PARTIAL||mode==OUTPUT_PUBLISHED)assert(result.code==GIN_HISTORY_REMOTE&&result.output_attempted);
  if(mode==CLEANUP||mode==QUARANTINE||mode==TRANSPORT)assert(result.code==GIN_HISTORY_TRANSPORT);
  if(mode==STOP_BEFORE||mode==STOP_HTTP||mode==STOP_FIRST||mode==STOP_LAST)assert(result.stopped&&result.code==GIN_HISTORY_IGNORE);
 }
 if(mode==EXPIRED||mode==CLOCK_FAIL||mode==CLOCK_BACK||mode==STOP_BEFORE||mode==PENDING_BEFORE)assert(!f.fetches);
 if(mode==OUTPUT_PARTIAL||mode==OUTPUT_PUBLISHED){
  struct stat st;
  assert(f.selected_appends==1&&!result.appended&&result.output.appended>0);
  assert(result.output.checkpoint.published==(mode==OUTPUT_PUBLISHED));
  assert(fstat(gin_account_sinks_window_output(f.sinks,1),&st)==0&&st.st_size==(off_t)result.output.appended);
 }
 if(mode==STOP_FIRST)assert(result.appended==1);
 if(mode==STOP_LAST)assert(result.appended==2);
 if(mode==SELECTED_OUTPUT)assert(gin_account_output_progress(f.output,&selected,&progress)<0);
 else assert(gin_account_output_progress(f.output,&selected,&progress)==0&&progress.anchor==0&&progress.unknown_before);
 if(output_fault){
  int readfd=openat(f.root.rootfd,"one/@peer/out",O_RDONLY|O_NOFOLLOW);assert(readfd>=0);
  assert(read(readfd,kept,sizeof(kept))==old_length&&!memcmp(kept,old_bytes,(size_t)old_length)&&close(readfd)==0);
  assert(gin_account_sinks_window_output(f.sinks,0)==oldfd&&fstat(oldfd,&after)==0);
  assert(before.st_dev==after.st_dev&&before.st_ino==after.st_ino&&before.st_size==after.st_size);
  assert(fcntl(oldfd,F_GETFL)==oldflags&&lseek(oldfd,0,SEEK_CUR)==offset);lease(f.root_path);
 }
 gin_history_recovery_free(result.retained);close_fixture(&f);
 printf("PASS deterministic focused recovery mode=%d\n",mode);fflush(stdout);
}
static void pressure(void)
{
 int mode;
 for(mode=0;mode<3;mode++) {
  struct fixture f;struct one_owner owner;unsigned wait=0;
  open_fixture(&f,NORMAL);memset(&owner,0,sizeof(owner));owner.in=&f.input;owner.topology=f.proposal;
  assert(one_check(&owner)==GIN_HISTORY_OK&&one_snapshot(&owner)==GIN_HISTORY_OK);
  assert(gin_history_recovery_new(&owner.destinations[owner.selected].scope,0,50,f.now,&owner.recovery)==GIN_HISTORY_OK);
  queue_row(&f,0,998,"retained-old");
  assert(one_drain(&owner)==GIN_HISTORY_OK&&owner.identities_count==1&&owner.identities[0].old);
  assert(owner.old_rows==1&&owner.old_bytes==gin_history_page_owned_bytes(owner.identities[0].old));
  {size_t room=GIN_HISTORY_OWNED_MAX-owner.old_bytes-gin_history_page_owned_bytes(gin_history_recovery_view(owner.recovery));
   assert(one_reserve(&owner,room,0,0)==GIN_HISTORY_OK&&one_reserve(&owner,room+1,0,0)==GIN_HISTORY_LIMIT);}
  queue_row(&f,0,999,"pressure");
  if(mode==0)owner.old_bytes=GIN_HISTORY_OWNED_MAX;
  if(mode==1)owner.identities_count=GIN_HISTORY_LIVE_ROWS_MAX;
  if(mode==2){owner.old_rows=GIN_HISTORY_ROWS_MAX;owner.inflight=1;}
  assert(one_drain(&owner)==GIN_HISTORY_LIMIT);
  assert(f.head==(mode==1?2u:1u)&&!f.selected_appends);
  assert(one_boundary(&owner,&wait)==GIN_HISTORY_OK);
  {size_t i;for(i=0;i<owner.identities_count;i++)gin_history_page_free(owner.identities[i].old);}
  gin_history_recovery_free(owner.recovery);close_fixture(&f);
 }
 puts("PASS preallocation bytes/rows and scoped-identity pressure without eviction");
}
static void guard(void)
{
 int mode;
 for(mode=0;mode<5;mode++) {
  struct fixture f;struct gin_account_history_one_result result;
  struct gin_account_history_handoff *handoff=NULL;enum gin_history_code failed;
  struct gin_account_history_one_input changed;struct gin_account_destination dest;
  struct gin_render_record *record=NULL;struct gin_history_page *page=NULL;struct gin_account_inventory *pending=NULL;
  open_fixture(&f,NORMAL);result=gin_account_history_one(&f.input);
  assert(gin_account_history_handoff_take(&result,1,&handoff)==GIN_HISTORY_OK);
  assert(gin_account_history_handoff_check(handoff,&f.input,1)==GIN_HISTORY_OK);
  queue_row(&f,1,30,"next-live");
  assert(gin_account_history_handoff_check(handoff,&f.input,1)==GIN_HISTORY_IGNORE);
  assert(gin_account_history_handoff_check(handoff,&f.input,0)==GIN_HISTORY_OK);
  assert(gin_account_dispatch_next_inventory_typed(&f.dispatch,&dest,&record,&page,&pending)==GIN_SESSION_OK&&!pending);
  assert(gin_account_history_handoff_classify(handoff,1,page)==GIN_HISTORY_OK);
  assert(gin_account_output_append(f.output,&dest,record,0).code==GIN_CHECKPOINT_OK);
  gin_render_record_free(record);gin_history_page_free(page);
  assert(gin_account_history_handoff_check(handoff,&f.input,1)==GIN_HISTORY_OK);
  changed=f.input;
  if(mode==0)changed.generation=2;
  if(mode==1)f.dispatch.pending=1;
  if(mode==2)f.stop.aborted=1;
  if(mode==3)f.now--;
  if(mode==4)changed.window_index=0;
  failed=gin_account_history_handoff_check(handoff,&changed,1);
  assert(failed!=GIN_HISTORY_OK&&failed!=GIN_HISTORY_NOMEM);
  f.dispatch.pending=0;f.stop.aborted=0;f.now++;
  assert(gin_account_history_handoff_check(handoff,&f.input,1)==failed);
  gin_account_history_handoff_free(handoff);close_fixture(&f);
 }
 puts("PASS handoff readiness defers queued work and latches generation/metadata/stop/clock/destination refusal");
}
static enum gin_history_code seed_observe(void *opaque,const struct gin_account_destination *dest,
 const struct gin_history_page *page,int selected)
{
 unsigned *calls=opaque;
 assert(dest->window_index==1&&selected&&gin_history_page_count(page)==1);
 (*calls)++;return GIN_HISTORY_OK;
}
static void seeded(void)
{
 int mode;
 for(mode=0;mode<5;mode++) {
  struct fixture f;struct gin_account_history_one_result result;
  const struct gin_history_page *seeds[2];unsigned observed=0;
  struct gin_account_history_one_live live={seeds,1,seed_observe,&observed,NULL};
  open_fixture(&f,NORMAL);
  queue_row(&f,mode==2?0:1,mode==1?10:5,"seed");
  seeds[0]=f.queue[0].page;f.queue[0].page=NULL;f.head=1;
  if(mode==3){seeds[1]=seeds[0];live.count=2;}
  if(mode==4)live.count=GIN_HISTORY_LIVE_ROWS_MAX+1u;
  if(mode==0||mode==3)queue_row(&f,1,30,"observed");
  result=gin_account_history_one_controlled(&f.input,&live);
  if(mode==0||mode==3) {
   const struct gin_history_page *view=gin_history_recovery_view(result.retained);
   assert(result.code==GIN_HISTORY_OK&&result.appended==4&&observed==1);
   assert(gin_history_page_row(view,0)->id==5&&gin_history_page_row(view,3)->id==30);
  } else {
   assert(result.code==(mode==1?GIN_HISTORY_CONFLICT:GIN_HISTORY_INVALID));
   assert(!result.appended&&!result.retained&&f.fetches==(mode==1?1u:0u));
  }
  /* The owner retains seed ownership through every success/failure unwind. */
  assert(gin_history_page_row(seeds[0],0)->id==(mode==1?10:5));
  gin_history_page_free((struct gin_history_page *)seeds[0]);
  gin_history_recovery_free(result.retained);close_fixture(&f);
 }
 puts("PASS borrowed seeded LIVE, duplicate merge, observed selected rows and conflict/scope/count refusal");
}
int main(int argc,char **argv)
{
 enum scenario mode;
 if(argc==3&&!strcmp(argv[1],"--lease-probe")){
  char path[4096];struct flock lock;int fd,rc,saved;
  alarm(3);assert(snprintf(path,sizeof(path),"%s/.gin.lock",argv[2])>0);
  fd=open(path,O_RDWR|O_NOFOLLOW|O_CLOEXEC);assert(fd>=0);
  memset(&lock,0,sizeof(lock));lock.l_type=F_WRLCK;lock.l_whence=SEEK_SET;
  rc=fcntl(fd,F_SETLK,&lock);saved=errno;assert(close(fd)==0);
  return rc<0&&(saved==EACCES||saved==EAGAIN)?0:1;
 }
 assert(argc==1);executable=argv[0];alarm(120);for(mode=NORMAL;mode<=TRANSPORT;mode++)run(mode);pressure();guard();seeded();return 0;}
