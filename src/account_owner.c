#define _POSIX_C_SOURCE 200809L
#include "account_owner.h"
#include "gin_input.h"
#include "gin_command.h"
#include "account_receive_hot.h"
#include "account_sinks_hot.h"
#include "account_history_handoff.h"
#include "history_values.h"
#include "connect_values.h"
#include <string.h>
#include <time.h>
struct owner {
 const struct gin_account_owner_input *in;
 struct gin_account_owner_result result;
 uint64_t now, deadline;
 int starting;
 struct gin_account_receive *receiver;
 struct gin_account_dispatch *dispatcher;
 struct gin_account_output *output;
 struct gin_account_destination *destinations;
 size_t count;
 struct gin_account_registry *registry;
 struct gin_account_sinks *sinks;
 struct gin_account_inventory *pending;
 struct gin_account_registry_scope scope;
 uint64_t generation, admission_deadline;
 size_t cold_windows, next_subscription, subscribed_source, subscribed_window;
 int admitting, joining;
 char query_nick[GIN_COMMAND_NICK_MAX+1u];
 size_t query_network;
 size_t query_window;
 uint64_t query_command_id,query_deadline;
 struct gin_account_history_handoff *handoffs[GIN_CONNECT_TOPICS_MAX];
 struct gin_account_history_one_input contexts[GIN_CONNECT_TOPICS_MAX];
 unsigned char ready[GIN_CONNECT_TOPICS_MAX];
 unsigned char suspended[GIN_CONNECT_TOPICS_MAX];
 size_t active_window;
 size_t retained_bytes, retained_rows;
 struct {size_t window;struct gin_history_page *page;} captured[GIN_HISTORY_LIVE_ROWS_MAX];
 size_t captured_count,captured_bytes;
};
static int boundary(void *opaque,unsigned *wait)
{
 struct owner *o=opaque;struct timespec ts;uint64_t now;
 if(clock_gettime(CLOCK_MONOTONIC,&ts) || ts.tv_sec<0 || ts.tv_nsec<0 || ts.tv_nsec>=1000000000L ||
    (uint64_t)ts.tv_sec>(UINT64_MAX-999u)/1000u) {
  o->result.code=GIN_ACCOUNT_OWNER_CLOCK;return 1;
 }
 now=(uint64_t)ts.tv_sec*1000u+(uint64_t)ts.tv_nsec/1000000u;
 if(now<o->now) {o->result.code=GIN_ACCOUNT_OWNER_CLOCK;return 1;}
 o->now=now;
 if((o->starting && o->deadline && now>=o->deadline) ||
    (o->admitting && now>=o->admission_deadline) ||
    (o->query_command_id && now>=o->query_deadline)) {
  o->result.code=GIN_ACCOUNT_OWNER_DEADLINE;return 1;
 }
 if(o->in->stop && (o->in->stop->aborted ||
    (o->in->stop->tick && o->in->stop->tick(o->in->stop->opaque,wait)))) {
  o->in->stop->aborted=1;o->result.stopped=1;return 1;
 }
 if(o->starting && o->deadline && *wait>o->deadline-now) *wait=(unsigned)(o->deadline-now);
 if(o->admitting && *wait>o->admission_deadline-now) *wait=(unsigned)(o->admission_deadline-now);
 if(o->query_command_id && *wait>o->query_deadline-now) *wait=(unsigned)(o->query_deadline-now);
 return 0;
}
static int service(struct owner *o,struct gin_account_receive *receiver,unsigned wait)
{
 struct timespec ts;
 if(boundary(o,&wait)) return 1;
 if(clock_gettime(CLOCK_REALTIME,&ts) || ts.tv_sec<0 ||
    (uint64_t)ts.tv_sec>((uint64_t)INT64_MAX-999u)/1000u) {
  o->result.code=GIN_ACCOUNT_OWNER_CLOCK;return 1;
 }
 o->result.receive=o->starting?
  gin_account_receive_startup_service(receiver,wait,(int64_t)ts.tv_sec*1000+ts.tv_nsec/1000000,gin_account_receive_epoch(receiver)):
  gin_account_receive_service(receiver,wait,(int64_t)ts.tv_sec*1000+ts.tv_nsec/1000000);
 if(o->result.receive!=GIN_CONNECT_OK) {o->result.code=GIN_ACCOUNT_OWNER_RECEIVE;return 1;}
 return boundary(o,&wait);
}
static enum gin_history_code observe_live(void *opaque,const struct gin_account_destination *d,
 const struct gin_history_page *page,int selected)
{
 struct owner *o=opaque;size_t i,bytes;const struct gin_history_row *row;
 struct gin_history_page *copy=NULL;enum gin_history_code code;
 unsigned wait=0;
 if(boundary(o,&wait)) return GIN_HISTORY_TRANSPORT;
 if(d->window_index==SIZE_MAX || d->window_index<o->cold_windows) return GIN_HISTORY_OK;
 if(d->window_index>=gin_account_registry_window_count(o->registry)) return GIN_HISTORY_ROUTE;
 if(o->handoffs[d->window_index]) {
  code=gin_account_history_handoff_check(o->handoffs[d->window_index],&o->contexts[d->window_index],0);
  if(code!=GIN_HISTORY_OK) return code;
  return gin_account_history_handoff_classify(o->handoffs[d->window_index],o->generation,page);
 }
 if(gin_history_page_source(page)!=GIN_HISTORY_LIVE || gin_history_page_count(page)!=1 ||
    !(row=gin_history_page_row(page,0)) || row->id<=0) return GIN_HISTORY_UNSUPPORTED;
 for(i=0;i<o->captured_count;i++) if(o->captured[i].window==d->window_index &&
    gin_history_page_row(o->captured[i].page,0)->id==row->id) {
  if(!gin_history_row_equal(gin_history_page_row(o->captured[i].page,0),row)) return GIN_HISTORY_CONFLICT;
  return selected?GIN_HISTORY_OK:GIN_HISTORY_IGNORE;
 }
 bytes=gin_history_page_owned_bytes(page);
 if(o->captured_count==GIN_HISTORY_LIVE_ROWS_MAX || bytes>GIN_HISTORY_OWNED_MAX-o->captured_bytes)
  return GIN_HISTORY_LIMIT;
 code=gin_history_copy_rows(gin_history_page_scope(page),&row,1,GIN_HISTORY_LIVE,NULL,&copy);
 if(code!=GIN_HISTORY_OK) return code;
 o->captured[o->captured_count].window=d->window_index;
 o->captured[o->captured_count++].page=copy;o->captured_bytes+=gin_history_page_owned_bytes(copy);
 return selected?GIN_HISTORY_OK:GIN_HISTORY_IGNORE;
}
static enum gin_history_code lifecycle_change(void *opaque,const struct gin_account_destination *d,
 const struct gin_account_window_change *change)
{
 struct owner *o=opaque;
 if(change->window_index!=d->window_index || d->window_index>=o->cold_windows ||
    d->role!=GIN_RENDER_CHANNEL)return GIN_HISTORY_UNSUPPORTED;
 if(change->state!=GIN_ACCOUNT_WINDOW_UNCHANGED) {
  o->suspended[d->window_index]=change->state==GIN_ACCOUNT_WINDOW_SUSPENDED;
  if(o->result.lifecycle_changes!=SIZE_MAX)o->result.lifecycle_changes++;
 }
 return GIN_HISTORY_OK;
}
static int drain(struct owner *o)
{
 unsigned wait=0;size_t i, budget=64;
 if(o->pending) return 0;
 while(budget-- && gin_account_receive_peek(o->receiver)) {
  struct gin_account_destination d;
  struct gin_render_record *record=NULL;struct gin_history_page *page=NULL;
  struct gin_account_window_change change={SIZE_MAX,GIN_ACCOUNT_WINDOW_UNCHANGED};
  int stop;struct gin_account_inventory *pending=NULL;enum gin_history_code admitted=GIN_HISTORY_OK;
  if(boundary(o,&wait)) return 1;
  o->result.dispatch=gin_account_dispatch_next_inventory_lifecycle(o->dispatcher,&d,&record,&page,&pending,&change);
  if(o->result.dispatch!=GIN_SESSION_OK) o->result.code=GIN_ACCOUNT_OWNER_DISPATCH;
  if(pending) {o->pending=pending;o->result.inventory_pending=1;return 0;}
  stop=o->result.code==GIN_ACCOUNT_OWNER_OK?boundary(o,&wait):0;
  if(!stop && o->result.code==GIN_ACCOUNT_OWNER_OK && record) {
   for(i=0;i<o->count;i++) if(o->destinations[i].network_index==d.network_index && o->destinations[i].window_index==d.window_index && o->destinations[i].role==d.role) break;
   if(i==o->count) o->result.code=GIN_ACCOUNT_OWNER_DISPATCH;
   else {
    if(change.window_index!=SIZE_MAX) admitted=lifecycle_change(o,&d,&change);
    else if(page) admitted=observe_live(o,&d,page,0);
    else if(d.window_index!=SIZE_MAX && d.window_index>=o->cold_windows) admitted=GIN_HISTORY_UNSUPPORTED;
    if(admitted!=GIN_HISTORY_OK && admitted!=GIN_HISTORY_IGNORE) {
     o->result.focused=admitted;
     if(!o->result.stopped && o->result.code==GIN_ACCOUNT_OWNER_OK)o->result.code=GIN_ACCOUNT_OWNER_HISTORY;
    } else if(admitted==GIN_HISTORY_OK) {
    struct gin_checkpoint_progress progress;
    struct gin_account_output_result r={GIN_CHECKPOINT_INVALID,0,{GIN_CHECKPOINT_INVALID,0,0},0};
    /* History may have advanced since registration. A live row preserves
     * the committed anchor, even when its own ID is much higher. */
    if(!gin_account_output_progress(o->output,&d,&progress))
     r=gin_account_output_append(o->output,&d,record,progress.anchor);
    o->result.output=r;o->result.cleanup_failed|=r.cleanup_failed;
    if(r.code!=GIN_CHECKPOINT_OK) o->result.code=GIN_ACCOUNT_OWNER_OUTPUT;
    else {o->result.appended++;o->result.terminal=d.terminal;}
    }
   }
  }
  gin_render_record_free(record);gin_history_page_free(page);
  if(stop || o->result.stopped || o->result.code!=GIN_ACCOUNT_OWNER_OK || o->result.terminal) return 1;
 }
 return 0;
}
static int resolve_inventory(struct owner *o)
{
 struct gin_account_registry_delta delta;size_t old=gin_account_registry_window_count(o->registry),i,j,nc;
 uint64_t previous=o->generation;unsigned wait=0;
 o->result.admission_phase=GIN_ACCOUNT_ADMISSION_INVENTORY;
 if(boundary(o,&wait)) return 1;
 o->result.dispatch=gin_account_dispatch_resolve_inventory(o->dispatcher,&o->pending,o->generation,&delta);
 if(o->result.dispatch!=GIN_SESSION_OK) {o->result.code=GIN_ACCOUNT_OWNER_DISPATCH;return 1;}
 o->result.inventory_pending=0;o->generation=delta.generation;
 o->result.inventory_generation=o->generation;
 if(!delta.windows_added) return 0;
 if(!o->admitting) {
  if(o->now>UINT64_MAX-60000u) {o->result.code=GIN_ACCOUNT_OWNER_CLOCK;return 1;}
  o->admission_deadline=o->now+60000u;o->admitting=1;
 }
 o->result.new_windows+=delta.windows_added;
 o->result.pending_windows+=delta.windows_added;
 nc=gin_account_registry_network_count(o->registry);
 o->result.admission_phase=GIN_ACCOUNT_ADMISSION_RESOURCES;
 for(i=old;i<gin_account_registry_window_count(o->registry);i++) {
  const struct gin_topology_window *w=gin_account_registry_window_at(o->registry,i);
  struct gin_account_sinks_hot_result added;struct gin_checkpoint_progress progress;
  struct gin_account_history_one_input *in=&o->contexts[i];
  struct gin_account_destination *d;
  if(nc+i>=GIN_CONNECT_TOPICS_MAX || boundary(o,&wait)) {
   if(!o->result.stopped && o->result.code==GIN_ACCOUNT_OWNER_OK)o->result.code=GIN_ACCOUNT_OWNER_INVALID;
   return 1;
  }
  d=&o->destinations[nc+i];
  added=gin_account_sinks_hot_append(o->sinks,&o->scope,o->generation,i);
  o->result.cleanup_failed|=added.cleanup_failed;
  if(added.code!=GIN_ACCOUNT_SINKS_HOT_OK) {o->result.code=GIN_ACCOUNT_OWNER_SINKS;return 1;}
  o->result.output=gin_account_output_hot_append(o->output,&o->scope,o->generation,i);
  o->result.cleanup_failed|=o->result.output.cleanup_failed;
  if(o->result.output.code!=GIN_CHECKPOINT_OK) {o->result.code=GIN_ACCOUNT_OWNER_OUTPUT;return 1;}
  for(j=0;j<nc;j++) if(gin_account_registry_network_at(o->registry,j)->id==w->network_id) break;
  if(j==nc) {o->result.code=GIN_ACCOUNT_OWNER_DISPATCH;return 1;}
  memset(d,0,sizeof(*d));d->network_index=j;d->window_index=i;d->role=GIN_RENDER_QUERY;
  if(gin_account_output_progress(o->output,d,&progress)) {o->result.code=GIN_ACCOUNT_OWNER_OUTPUT;return 1;}
  o->count=nc+i+1;
  in->root=o->in->root;in->sinks=o->sinks;in->plan=o->in->plan;
  in->receiver=o->receiver;in->dispatcher=o->dispatcher;in->output=o->output;
  in->registry=o->registry;in->scope=&o->scope;in->generation=o->generation;
  in->new_window_first=old;in->new_window_count=delta.windows_added;in->window_index=i;
  in->http=&o->in->settings->http;in->policy=&o->in->settings->policy;
  in->credential=o->in->credential;in->encryption=o->in->encryption;
 }
 for(i=o->cold_windows;i<old;i++) {
  o->contexts[i].generation=o->generation;
  if(o->handoffs[i] && gin_account_history_handoff_reconcile(o->handoffs[i],&o->contexts[i],previous)!=GIN_HISTORY_OK) {
   o->result.code=GIN_ACCOUNT_OWNER_HISTORY;return 1;
  }
 }
 return 0;
}
static int advance_admission(struct owner *o)
{
 size_t total=gin_account_registry_window_count(o->registry),i,j,n;unsigned wait=0;
 if(!o->admitting || o->pending) return 0;
 if(boundary(o,&wait)) return 1;
 o->result.admission_phase=GIN_ACCOUNT_ADMISSION_SUBSCRIPTION;
 if(o->joining) {
  const struct gin_connect_topic_status *source=gin_account_receive_source(o->receiver,o->subscribed_source);
  if(!source) {o->result.code=GIN_ACCOUNT_OWNER_RECEIVE;return 1;}
  if(source->state!=GIN_CONNECT_TOPIC_JOINED) return 0;
  o->result.dispatch=gin_account_dispatch_admit_window(o->dispatcher,&o->scope,o->generation,o->subscribed_window);
  if(o->result.dispatch!=GIN_SESSION_OK) {o->result.code=GIN_ACCOUNT_OWNER_DISPATCH;return 1;}
  o->joining=0;o->next_subscription++;
 }
 if(o->next_subscription<total) {
  const struct gin_topology_window *w;
  char topic[GIN_WS_TOPIC_CAP],expected[GIN_WS_TOPIC_CAP];
  if(gin_account_receive_peek(o->receiver)) return 0;
  if(gin_account_receive_query_result(o->receiver).outcome!=GIN_QUERY_NONE) return 0;
  w=gin_account_registry_window_at(o->registry,o->next_subscription);
  o->result.receive=gin_account_receive_subscribe_query_live(o->receiver,w->name.input_network_slug,
     w->name.original_wire_target,o->scope.epoch,&o->subscribed_source);
  if(o->result.receive==GIN_CONNECT_INVALID && gin_account_receive_state(o->receiver)==GIN_CONNECT_READY) {
   struct gin_liveness_status status=gin_account_receive_liveness_status(o->receiver);
   unsigned pending_work=1;
   enum gin_connect_code code=gin_account_receive_http_wait_budget(o->receiver,&pending_work);
   if(status.state==GIN_LIVENESS_CLOCK_ERROR) {o->result.code=GIN_ACCOUNT_OWNER_CLOCK;return 1;}
   if(status.heartbeat==GIN_HEARTBEAT_QUEUED || status.heartbeat==GIN_HEARTBEAT_WRITING) return 0;
   if(code==GIN_CONNECT_OK && !pending_work) return 0;
   if(code!=GIN_CONNECT_OK) o->result.receive=code;
  }
  if(o->result.receive!=GIN_CONNECT_OK) {o->result.code=GIN_ACCOUNT_OWNER_RECEIVE;return 1;}
  {const struct gin_connect_subscription *sub=gin_account_registry_source_at(o->registry,o->subscribed_source);
   const struct gin_connect_topic_status *source=gin_account_receive_source(o->receiver,o->subscribed_source);
   if(!sub || !source || gin_ws_topic(o->scope.topic_subject,sub->network,sub->target,topic,sizeof(topic),&n)!=GIN_WS_VALUE_OK ||
      gin_ws_topic(o->scope.topic_subject,w->name.input_network_slug,w->name.original_wire_target,expected,sizeof(expected),&n)!=GIN_WS_VALUE_OK ||
      strcmp(topic,expected) || strcmp(topic,source->topic)) {o->result.code=GIN_ACCOUNT_OWNER_RECEIVE;return 1;}}
  o->subscribed_window=o->next_subscription;o->joining=1;return 0;
 }
 if(gin_account_receive_state(o->receiver)!=GIN_CONNECT_READY) return 0;
 for(i=o->cold_windows;i<total;i++) {
  struct gin_account_history_one_input *in=&o->contexts[i];
  if(o->ready[i]) continue;
  o->result.admission_phase=GIN_ACCOUNT_ADMISSION_HISTORY;
  if(!o->handoffs[i]) {
   struct gin_account_history_one_result r;
   const struct gin_history_page *seeds[GIN_HISTORY_LIVE_ROWS_MAX];size_t count=0,bytes,rows;
   struct gin_http_control stop={boundary,o,0};
   struct gin_account_history_one_live live={seeds,0,observe_live,o,lifecycle_change};
   for(j=0;j<o->captured_count;j++) if(o->captured[j].window==i) seeds[count++]=o->captured[j].page;
   live.count=count;in->deadline_ms=o->admission_deadline;in->stop=&stop;
   r=gin_account_history_one_controlled(in,&live);in->stop=NULL;
   o->result.focused=r.code;o->result.appended+=r.old_appended;
   if(r.output_attempted) o->result.output=r.output;
   o->result.focused_appended+=r.appended;
   o->result.cleanup_failed|=r.cleanup_failed;o->result.quarantined|=r.quarantined;
   if(r.pending && !r.appended && r.code==GIN_HISTORY_STALE) {
    o->pending=r.pending;o->result.inventory_pending=1;gin_history_recovery_free(r.retained);return 0;
   }
   if(r.code!=GIN_HISTORY_OK || r.incomplete || r.stopped) {
    if(r.pending) {o->pending=r.pending;o->result.inventory_pending=1;}
    gin_history_recovery_free(r.retained);
    if(o->result.code==GIN_ACCOUNT_OWNER_OK && !o->result.stopped) o->result.code=GIN_ACCOUNT_OWNER_HISTORY;
    return 1;
   }
   bytes=gin_history_page_owned_bytes(gin_history_recovery_view(r.retained));
   rows=gin_history_page_count(gin_history_recovery_view(r.retained));
   if(bytes>GIN_HISTORY_OWNED_MAX-o->retained_bytes || rows>GIN_HISTORY_ROWS_MAX-o->retained_rows) {
    gin_history_recovery_free(r.retained);o->result.focused=GIN_HISTORY_LIMIT;o->result.code=GIN_ACCOUNT_OWNER_HISTORY;return 1;
   }
   o->result.focused=gin_account_history_handoff_take(&r,o->generation,&o->handoffs[i]);
   gin_history_recovery_free(r.retained);
   if(o->result.focused!=GIN_HISTORY_OK) {o->result.code=GIN_ACCOUNT_OWNER_HISTORY;return 1;}
   o->retained_bytes+=bytes;o->retained_rows+=rows;
   for(j=0;j<o->captured_count;) {
    if(o->captured[j].window!=i) {j++;continue;}
    o->captured_bytes-=gin_history_page_owned_bytes(o->captured[j].page);
    gin_history_page_free(o->captured[j].page);
    o->captured[j]=o->captured[--o->captured_count];
   }
  }
  {struct gin_http_control stop={boundary,o,0};
   in->stop=&stop;o->result.focused=gin_account_history_handoff_check(o->handoffs[i],in,1);in->stop=NULL;}
  if(o->result.focused==GIN_HISTORY_IGNORE) return 0;
  if(o->result.focused!=GIN_HISTORY_OK) {
   if(!o->result.stopped && o->result.code==GIN_ACCOUNT_OWNER_OK)o->result.code=GIN_ACCOUNT_OWNER_HISTORY;
   return 1;
  }
  o->ready[i]=1;o->result.ready_windows++;o->result.pending_windows--;
  if(o->in->phase) o->in->phase(o->in->phase_context,3);
  return 0;
 }
 o->admitting=0;o->result.admission_phase=GIN_ACCOUNT_ADMISSION_LIVE;return 0;
}
static enum gin_history_code bootstrap_inventory(void *opaque,struct gin_account_inventory *proposal)
{
 struct owner *o=opaque;
 o->pending=proposal;o->result.inventory_pending=1;
 return resolve_inventory(o)?(o->result.stopped?GIN_HISTORY_IGNORE:GIN_HISTORY_ROUTE):GIN_HISTORY_OK;
}
static enum gin_history_code bootstrap_live(void *opaque,const struct gin_account_destination *d,
 const struct gin_history_page *page)
{ return observe_live(opaque,d,page,0); }
static int retryable_loss(struct owner *o)
{
 struct gin_liveness_status status=gin_account_receive_liveness_status(o->receiver);
 return (o->result.receive==GIN_CONNECT_CLOSED && status.reason==GIN_LIVENESS_REASON_PEER_CLOSE) ||
        (o->result.receive==GIN_CONNECT_TRANSPORT && status.reason==GIN_LIVENESS_REASON_IO);
}
static int recover_history(struct owner *o)
{
 const struct gin_account_owner_input *in=o->in;
 struct gin_http_control control={boundary,o,0};
 struct gin_account_history_bootstrap_input b={o->receiver,o->dispatcher,o->output,in->plan,in->topology,&in->settings->http,&in->settings->policy,in->credential,in->chantypes,in->encryption,&control};
 struct gin_account_history_bootstrap_owner owner={&o->scope,bootstrap_inventory,bootstrap_live,o,
   lifecycle_change,o->starting?o->deadline:0};
 o->result.history=gin_account_history_bootstrap_controlled(&b,&owner);
 o->result.cleanup_failed|=o->result.history.cleanup_failed;
 o->result.quarantined|=o->result.history.quarantined;
 if(o->result.history.code!=GIN_HISTORY_OK || o->result.history.incomplete) {
  if(o->result.code==GIN_ACCOUNT_OWNER_OK && !o->result.stopped) o->result.code=GIN_ACCOUNT_OWNER_HISTORY;
  return 1;
 }
 return 0;
}

/* Subscriptions survive a retry, but a focused LIVE handoff belongs to
 * the old socket. Capture new frames during cold history, then run each
 * query through the same bounded admission path before enabling its FIFO. */
static int recover_inventory(struct owner *o)
{
 size_t i,total=gin_account_registry_window_count(o->registry);
 unsigned wait=0;
 if(boundary(o,&wait)) return 1;
 if(total>o->cold_windows) {
  if(o->now>UINT64_MAX-60000u) {o->result.code=GIN_ACCOUNT_OWNER_CLOCK;return 1;}
  o->admission_deadline=o->now+60000u;
  o->admitting=1;
  for(i=o->cold_windows;i<total;i++) {
   gin_account_history_handoff_free(o->handoffs[i]);
   o->handoffs[i]=NULL;
   o->ready[i]=0;
  }
  /* Only dynamic windows own handoffs or contribute to these counters.
   * cold_windows is the immutable size of the startup plan. */
  o->retained_bytes=o->retained_rows=0;
  o->result.ready_windows=0;
  o->result.pending_windows=total-o->cold_windows;
 }
 if(resolve_inventory(o)) return 1;
 return recover_history(o);
}
static int send_tick(void *opaque,unsigned *wait)
{
 struct owner *o=opaque;
 if(drain(o) || o->pending || service(o,o->receiver,0) || drain(o) || o->pending) return 1;
 if(o->active_window!=SIZE_MAX && o->suspended[o->active_window]) return 1;
 o->result.receive=gin_account_receive_http_wait_budget(o->receiver,wait);
 if(o->result.receive!=GIN_CONNECT_OK) {o->result.code=GIN_ACCOUNT_OWNER_RECEIVE;return 1;}
 if(*wait>10u) *wait=10u;
 return boundary(o,wait);
}
static void query_take(struct gin_account_receive *receiver,
 struct gin_account_fifo_result *fifo,uint64_t *pending)
{
 struct gin_query_result r;
 if(!receiver || !fifo || !*pending) return;
 r=gin_account_receive_query_result(receiver);
 if(r.operation_id!=*pending || r.outcome==GIN_QUERY_NONE || r.outcome==GIN_QUERY_PENDING) return;
 if(gin_account_receive_query_take(receiver,&r)==1) {
  fifo->query_terminal=r;fifo->has_query_terminal=1;*pending=0;
 }
}
/* No FIFO read borrows a destination across unprocessed WSS work. This also
 * covers frames buffered while the preceding synchronous HTTP call unwound. */
static int input_guard(struct owner *o,size_t index,size_t networks)
{
 size_t window=index<networks?SIZE_MAX:index-networks;
 struct gin_account_dispatch_hot_result status;
 unsigned wait=0;
 if(boundary(o,&wait) || drain(o)) return -1;
 if(o->pending || o->admitting) return 0;
 if(service(o,o->receiver,0) || drain(o)) return -1;
 if(o->pending || o->admitting) return 0;
 if(gin_account_receive_state(o->receiver)!=GIN_CONNECT_READY ||
    !gin_account_receive_drained(o->receiver) || gin_account_receive_peek(o->receiver))return 0;
 if(window!=SIZE_MAX && o->suspended[window]) return 0;
 status=gin_account_dispatch_hot_status(o->dispatcher,o->receiver,o->registry,&o->scope,o->generation,window);
 if(status.code!=GIN_SESSION_OK || status.proposal_pending ||
    (window!=SIZE_MAX && !status.window_admitted)) {o->result.code=GIN_ACCOUNT_OWNER_DISPATCH;return -1;}
 if(window!=SIZE_MAX && window>=o->cold_windows) {
  struct gin_http_control stop={boundary,o,0};
  if(!o->ready[window] || !o->handoffs[window]) return 0;
  o->contexts[window].stop=&stop;
  o->result.focused=gin_account_history_handoff_check(o->handoffs[window],&o->contexts[window],1);
  o->contexts[window].stop=NULL;
  if(o->result.focused==GIN_HISTORY_IGNORE) return 0;
  if(o->result.focused!=GIN_HISTORY_OK) {
   if(o->result.code==GIN_ACCOUNT_OWNER_OK && !o->result.stopped)o->result.code=GIN_ACCOUNT_OWNER_HISTORY;
   return -1;
  }
 }
 return 1;
}
static int suspend_part(struct owner *o,int64_t network,const char *target)
{
 struct gin_name name;size_t i;
 const struct gin_topology_network *n=NULL;
 for(i=0;i<gin_account_registry_network_count(o->registry);i++) {
  n=gin_account_registry_network_at(o->registry,i);if(n->id==network)break;
 }
 if(i==gin_account_registry_network_count(o->registry) ||
    gin_name_prepare(n->slug,target,o->in->chantypes,&name)<0)return -1;
 for(i=0;i<gin_account_registry_window_count(o->registry);i++) {
  const struct gin_topology_window *w=gin_account_registry_window_at(o->registry,i);
  if(w->network_id==network && w->role==GIN_REMOTE_CHANNEL &&
     !strcmp(w->name.canonical_target,name.canonical_target))o->suspended[i]=1;
 }
 return 0;
}
static struct gin_account_owner_result run(const struct gin_account_owner_input *in,struct gin_account_fifo_result *fifo)
{
 struct owner o;
 struct gin_account_receive *receiver=NULL;
 struct gin_account_dispatch *dispatcher=NULL;
 struct gin_account_sinks *sinks=NULL;
 struct gin_account_output *output=NULL;
 struct gin_connect_settings settings;
 const struct gin_liveness_settings heartbeat={30000u,10000u,1000u,30000u,1};
 struct gin_account_destination destinations[GIN_CONNECT_TOPICS_MAX];
 struct gin_input parsers[GIN_CONNECT_TOPICS_MAX];
 unsigned wait=0;size_t nc,wc,i,j,count=0,sweep,input_cursor=0;
 unsigned startup_ms;
 int reconnected = 0;
 uint64_t query_pending=0;
 memset(&o,0,sizeof(o));o.in=in;o.starting=1;o.result.code=GIN_ACCOUNT_OWNER_INVALID;
 o.active_window=SIZE_MAX;o.query_window=SIZE_MAX;
 memset(parsers,0,sizeof(parsers));
 if(!in || !in->root || !in->plan || !in->topology || !in->settings ||
    !in->credential || !in->chantypes || in->encryption!=GIN_RENDER_MODE_PLAIN ||
    (in->liveness && in->liveness->max_retries)) return o.result;
 o.result.code=GIN_ACCOUNT_OWNER_OK;
 if(boundary(&o,&wait)) goto done;
 startup_ms=gin_account_plan_startup_ms(in->plan);
 if(o.now>UINT64_MAX-startup_ms) {o.result.code=GIN_ACCOUNT_OWNER_CLOCK;goto done;}
 o.deadline=o.now+startup_ms;
 /* The facade's one-shot start has three synchronous transfers (config, /me,
  * upgrade), without a controlled-start entrypoint. Conserve the aggregate
  * allowance across all three.
  * Stop is checked on either side, not inside that borrowed legacy API. */
 settings=*in->settings;
 if(boundary(&o,&wait)) goto done;
 {
  long cap=(long)((o.deadline-o.now)/3u);
  if(cap<1) {o.result.code=GIN_ACCOUNT_OWNER_DEADLINE;goto done;}
  if(settings.http.total_ms>cap) settings.http.total_ms=cap;
  if(settings.http.connect_ms>settings.http.total_ms) settings.http.connect_ms=settings.http.total_ms;
 }
 o.result.receive=gin_account_receive_new_hot(&settings,in->credential,in->plan,in->chantypes,&receiver);
 if(o.result.receive!=GIN_CONNECT_OK) {o.result.code=GIN_ACCOUNT_OWNER_RECEIVE;goto done;}
 o.result.receive=gin_account_receive_set_liveness(receiver,in->liveness?in->liveness:&heartbeat);
 if(o.result.receive!=GIN_CONNECT_OK) {o.result.code=GIN_ACCOUNT_OWNER_RECEIVE;goto done;}
 if(boundary(&o,&wait)) goto done;
 o.result.receive=gin_account_receive_start(receiver);
 if(o.result.receive!=GIN_CONNECT_OK) {o.result.code=GIN_ACCOUNT_OWNER_RECEIVE;goto done;}
 while(gin_account_receive_state(receiver)!=GIN_CONNECT_READY || !gin_account_receive_drained(receiver))
  if(service(&o,receiver,10)) goto done;
 if(boundary(&o,&wait)) goto done;
 if(in->phase) in->phase(in->phase_context,1);
 if(boundary(&o,&wait)) goto done;
 {struct gin_account_sinks_result r=gin_account_sinks_new(in->root,in->credential,in->plan,in->chantypes,&sinks);
  o.result.sinks=r;
  o.result.cleanup_failed|=r.cleanup_failed;
  if(r.code!=GIN_ACCOUNT_SINKS_OK) {o.result.code=GIN_ACCOUNT_OWNER_SINKS;goto done;}}
 if(boundary(&o,&wait)) goto done;
 {struct gin_account_output_result r=gin_account_output_new(in->root,sinks,in->plan,receiver,in->chantypes,in->encryption,&output);
  o.result.output=r;
  o.result.cleanup_failed|=r.cleanup_failed;
  if(r.code!=GIN_CHECKPOINT_OK) {o.result.code=GIN_ACCOUNT_OWNER_OUTPUT;goto done;}}
 nc=gin_account_plan_network_count(in->plan);wc=gin_account_plan_window_count(in->plan);
 if(nc>GIN_CONNECT_TOPICS_MAX || wc>GIN_CONNECT_TOPICS_MAX-nc) {o.result.code=GIN_ACCOUNT_OWNER_INVALID;goto done;}
 count=nc+wc;
 for(i=0;i<count;i++) {
  struct gin_account_destination *d=&destinations[i];struct gin_checkpoint_progress p;
  memset(d,0,sizeof(*d));d->window_index=SIZE_MAX;d->network_index=i;d->role=GIN_RENDER_STATUS;
  if(i>=nc) {
   const struct gin_topology_window *w=gin_account_plan_window_at(in->plan,i-nc);
   for(j=0;j<nc;j++) if(gin_account_plan_network_at(in->plan,j)->id==w->network_id) break;
   if(j==nc) {o.result.code=GIN_ACCOUNT_OWNER_INVALID;goto done;}
   d->network_index=j;d->window_index=i-nc;d->role=w->role==GIN_REMOTE_CHANNEL?GIN_RENDER_CHANNEL:GIN_RENDER_QUERY;
  }
  if(gin_account_output_progress(output,d,&p)) {o.result.code=GIN_ACCOUNT_OWNER_OUTPUT;goto done;}
 }
 o.receiver=receiver;o.dispatcher=dispatcher;o.output=output;
 o.destinations=destinations;o.count=count;
 o.sinks=sinks;o.cold_windows=wc;o.next_subscription=wc;
 {const struct gin_account_identity *id=gin_account_receive_identity(receiver);
  o.scope.origin=id->origin;o.scope.subject_uuid=id->subject_id;o.scope.topic_subject=id->subject_name;
  o.scope.chantypes=in->chantypes;o.scope.epoch=gin_account_receive_epoch(receiver);
  if(gin_account_registry_new_with_network_topics(in->topology,&o.scope,
      gin_account_plan_has_network_topics(in->plan),&o.registry)!=GIN_ACCOUNT_REGISTRY_OK) {
   o.result.code=GIN_ACCOUNT_OWNER_DISPATCH;goto done;
  }
  o.scope=*gin_account_registry_scope(o.registry);
  o.result.dispatch=gin_account_dispatch_new_hot(receiver,in->plan,in->topology,o.registry,in->chantypes,in->encryption,&dispatcher);
  o.dispatcher=dispatcher;
  if(o.result.dispatch!=GIN_SESSION_OK) {o.result.code=GIN_ACCOUNT_OWNER_DISPATCH;goto done;}
  if(gin_account_sinks_hot_bind(sinks,o.registry,&o.scope,0).code!=GIN_ACCOUNT_SINKS_HOT_OK) {o.result.code=GIN_ACCOUNT_OWNER_SINKS;goto done;}
  o.result.output=gin_account_output_hot_bind(output,o.registry,&o.scope,0);
  if(o.result.output.code!=GIN_CHECKPOINT_OK) {o.result.code=GIN_ACCOUNT_OWNER_OUTPUT;goto done;}
 }
 if(recover_history(&o)) goto done;
 if(boundary(&o,&wait)) goto done;
 o.starting=0;
 if(in->phase) in->phase(in->phase_context,2);
 for(;;) {
  query_take(receiver,fifo,&query_pending);
  if(o.pending && resolve_inventory(&o)) goto done;
  if(advance_admission(&o)) goto done;
  if(drain(&o)) goto done;
  if(o.pending) continue;
  if(service(&o,receiver,10)) {
  recover_peer:
      if(o.result.code != GIN_ACCOUNT_OWNER_RECEIVE ||
         !retryable_loss(&o) ||
         reconnected || o.pending || o.admitting || query_pending ||
         o.query_command_id || o.result.stopped || boundary(&o,&wait)) goto done;
      reconnected = 1;
      unsigned i;
      const struct timespec delay = {0, 10000000L};
      for (i = 0; i < 120 && gin_account_receive_liveness_status(receiver).retry_wait_ms > 0; i++) {
          if (boundary(&o, &wait)) goto done;
          nanosleep(&delay, NULL);
      }
      o.result.receive = gin_account_receive_start(receiver);
      if(o.result.receive != GIN_CONNECT_OK) goto done;
      o.result.code = GIN_ACCOUNT_OWNER_OK;
      o.starting = 1;
      o.deadline = o.now + 15000u;
      while (gin_account_receive_state(receiver) != GIN_CONNECT_READY || !gin_account_receive_peek(receiver)) {
          if (service(&o, receiver, 10)) goto done;
      }
      o.starting = 0;
      if (!gin_account_dispatch_rebind(dispatcher)) {
          o.result.code = GIN_ACCOUNT_OWNER_DISPATCH;
          goto done;
      }
      o.scope = *gin_account_registry_scope(o.registry);
      if (gin_account_sinks_rebind(sinks) == 0 || gin_account_output_rebind(output) == 0) {
          o.result.code = GIN_ACCOUNT_OWNER_OUTPUT;
          goto done;
      }
      if (drain(&o)) goto done;
      if (!o.pending) {
          o.result.code = GIN_ACCOUNT_OWNER_DISPATCH;
          goto done;
      }
      if (recover_inventory(&o)) goto done;
      continue;
  }
  query_take(receiver,fifo,&query_pending);
  if(advance_admission(&o)) goto done;
  if(drain(&o)) goto done;
  query_take(receiver,fifo,&query_pending);
  if(o.query_command_id && o.query_window!=SIZE_MAX && o.suspended[o.query_window]) {
   fifo->query_submission_id=o.query_command_id;fifo->has_query_submission=1;
   fifo->query_submission_code=GIN_QUERY_UNAVAILABLE;
   fifo->query_unsubmitted_id=o.query_command_id;o.query_command_id=0;
  }
  if(o.query_command_id && !o.pending && !o.admitting) {
   const struct gin_topology_network *n=gin_account_plan_network_at(in->plan,o.query_network);
   if(boundary(&o,&wait)) goto done;
   if(o.now>=o.query_deadline) {o.result.code=GIN_ACCOUNT_OWNER_DEADLINE;goto done;}
   fifo->query_submission_id=o.query_command_id;fifo->has_query_submission=1;
   fifo->query_submission_code=gin_account_receive_open_query(receiver,gin_account_dispatch_hot_topology(dispatcher),
    n->slug,o.query_nick,in->chantypes,GIN_QUERY_MODE_PLAIN,o.query_command_id,(unsigned)(o.query_deadline-o.now));
   /* BUSY admits no Native operation. Keep this single owned command/ID and
    * its original deadline while WSS/heartbeats run; never replay an admission. */
   if(fifo->query_submission_code!=GIN_QUERY_BUSY) {
    if(fifo->query_submission_code==GIN_QUERY_OK)query_pending=o.query_command_id;
    o.query_command_id=0;
   }
  }
  if(o.query_command_id) continue;
  if(query_pending || o.pending || o.admitting) continue;
  /* One bounded parser step per descriptor per sweep; EOF/AGAIN never retry
   * inline. Borrow sinks without changing flags or opening the root lock. */
  for(sweep=0;fifo && sweep<o.count;sweep++) {
   struct gin_record record;enum gin_input_result ir;
   struct gin_command command;enum gin_command_code parsed;
   const struct gin_topology_network *n;
   const struct gin_topology_window *w;
   struct gin_send_route route;struct gin_send_settings send_settings;
   struct gin_http_control operation={send_tick,&o,0};
   struct gin_root borrowed=*in->root;
   int fd,guard;
   i=input_cursor;input_cursor=(input_cursor+1u)%o.count;
   if(o.pending || o.admitting) break;
   guard=input_guard(&o,i,nc);
   if(guard<0) goto recover_peer;
   if(!guard) {if(o.pending || o.admitting)break;continue;}
   fd=i<nc?gin_account_sinks_network_input(sinks,i):gin_account_sinks_window_input(sinks,i-nc);
   ir=gin_input_next(&parsers[i],fd,&record);
   if(ir==GIN_INPUT_ERROR) {o.result.code=GIN_ACCOUNT_OWNER_INVALID;goto done;}
   if(ir==GIN_INPUT_REJECTED) {
    fifo->rejected++;fifo->command=GIN_COMMAND_INVALID;o.result.code=GIN_ACCOUNT_OWNER_INPUT;goto done;
   }
   if(ir!=GIN_INPUT_LINE) continue;
   parsed=gin_command_parse(record.data,record.length,in->chantypes,&command);
   if(parsed!=GIN_COMMAND_OK || (i<nc && command.kind==GIN_COMMAND_SEND)) {
    fifo->rejected++;fifo->command=parsed==GIN_COMMAND_OK?GIN_COMMAND_UNSUPPORTED:parsed;
    o.result.code=GIN_ACCOUNT_OWNER_INPUT;goto done;
   }
   w=i<nc?NULL:gin_account_registry_window_at(o.registry,i-nc);
   j=i;
   if(w)for(j=0;j<nc && gin_account_registry_network_at(o.registry,j)->id!=w->network_id;j++) { }
   if(j>=nc || (w && w->role!=GIN_REMOTE_CHANNEL && w->role!=GIN_REMOTE_QUERY)) {o.result.code=GIN_ACCOUNT_OWNER_INVALID;goto done;}
   n=gin_account_registry_network_at(o.registry,j);
   if(fifo->operations==UINT64_MAX) {o.result.code=GIN_ACCOUNT_OWNER_INVALID;goto done;}
   fifo->operations++;
   if(command.kind==GIN_COMMAND_QUERY) {
    if(o.now>UINT64_MAX-5000u || command.length>GIN_COMMAND_NICK_MAX) {o.result.code=GIN_ACCOUNT_OWNER_INVALID;goto done;}
    memcpy(o.query_nick,command.data,command.length+1u);o.query_network=j;
    o.query_window=i<nc?SIZE_MAX:i-nc;
    o.query_command_id=fifo->operations;o.query_deadline=o.now+5000u;break;
   }
   route.network_slug=n->slug;route.chantypes=in->chantypes;route.mode=GIN_SEND_MODE_PLAIN;
   send_settings.auth=in->settings->http;send_settings.protocol=in->settings->policy;
   if(command.kind==GIN_COMMAND_SEND) {
    route.wire_target=w->name.original_wire_target;
    route.role=w->role==GIN_REMOTE_CHANNEL?GIN_SEND_ROLE_CHANNEL:GIN_SEND_ROLE_QUERY;
    o.active_window=i-nc;
    fifo->terminal=gin_send_plain_controlled(in->root,&send_settings,in->credential,&route,
      fifo->operations,command.data,command.length,&operation);
    fifo->has_terminal=1;
   } else {
    route.wire_target=(const char *)command.data;route.role=GIN_SEND_ROLE_CHANNEL;
    if(command.kind==GIN_COMMAND_PART && suspend_part(&o,n->id,route.wire_target)) {o.result.code=GIN_ACCOUNT_OWNER_INVALID;goto done;}
    fifo->control_terminal=command.kind==GIN_COMMAND_PART ?
     gin_control_part_controlled(&borrowed,&send_settings,in->credential,&route,fifo->operations,&operation) :
     gin_control_join_controlled(&borrowed,&send_settings,in->credential,&route,fifo->operations,&operation);
    fifo->has_control_terminal=1;
    /* A JOINED processed during PART's preflight/HTTP cannot authorize later
     * input. Conservatively require a new checked transition after return,
     * also for failed/uncertain PART; never infer membership from its receipt. */
    if(command.kind==GIN_COMMAND_PART && suspend_part(&o,n->id,route.wire_target)) {o.result.code=GIN_ACCOUNT_OWNER_INVALID;goto done;}
   }
   o.active_window=SIZE_MAX;
   if(boundary(&o,&wait) || o.result.code!=GIN_ACCOUNT_OWNER_OK || o.result.terminal) goto done;
  }
 }
 done:
 if(fifo && o.query_command_id)fifo->query_unsubmitted_id=o.query_command_id;
 /* Every early service/drain/stop exit converges here. Preserve an already
  * completed receipt first; close only resolves a still-pending operation. */
 query_take(receiver,fifo,&query_pending);
 if(query_pending) {
  gin_account_receive_close(receiver);
  query_take(receiver,fifo,&query_pending);
 }
 for(i=0;i<GIN_CONNECT_TOPICS_MAX;i++) gin_account_history_handoff_free(o.handoffs[i]);
 for(i=0;i<o.captured_count;i++) gin_history_page_free(o.captured[i].page);
 if(output && gin_account_output_close(&output)) o.result.cleanup_failed=1;
 gin_account_dispatch_free(dispatcher);
 gin_account_inventory_free(o.pending);
 if(sinks && gin_account_sinks_close(sinks)) o.result.cleanup_failed=1;
 if(receiver) {
  gin_account_receive_close(receiver);
  o.result.cleanup_failed|=gin_account_receive_cleanup_failed(receiver);
  o.result.quarantined|=gin_account_receive_quarantined(receiver);
  if(!o.result.quarantined) gin_account_receive_free(receiver);
 }
 gin_account_registry_free(o.registry);
 if(o.result.code==GIN_ACCOUNT_OWNER_OK && in) (void)boundary(&o,&wait);
 if(o.result.code==GIN_ACCOUNT_OWNER_OK && o.result.cleanup_failed) o.result.code=GIN_ACCOUNT_OWNER_CLEANUP;
 return o.result;
}
struct gin_account_owner_result gin_account_owner_run(const struct gin_account_owner_input *in)
{
 return run(in,NULL);
}
struct gin_account_fifo_result gin_account_owner_run_fifo(const struct gin_account_owner_input *in)
{
 struct gin_account_fifo_result r;
 memset(&r,0,sizeof(r));r.owner=run(in,&r);return r;
}
