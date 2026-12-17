/* Immutable recovered-view ownership and scoped LIVE overlap classification. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "account_history_handoff.h"
#include "history_values.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
struct gin_account_inventory { int marker; };
static int allocation_fail;
static const struct gin_history_scope *current_scope;
static enum gin_history_code current_code;
static void *handoff_malloc(size_t n){return allocation_fail?NULL:malloc(n);}
#define malloc handoff_malloc
#include "../src/account_history_handoff.c"
#undef malloc
/* This unit proves ownership/classification, not live authority. The composed
 * owner and HTTPS/WSS fixtures exercise the actual current-context guard. */
const struct gin_account_registry_scope *gin_account_registry_scope(const struct gin_account_registry *r)
{
	(void)r;
	return NULL;
}

uint64_t gin_account_receive_epoch(const struct gin_account_receive *r)
{
	(void)r;
	return 0;
}
enum gin_history_code gin_account_history_one_current(const struct gin_account_history_one_input *in,
 uint64_t *last,struct gin_history_scope *scope)
{(void)in;(void)last;if(!current_scope)return GIN_HISTORY_INVALID;*scope=*current_scope;return current_code;}
int gin_account_receive_drained(const struct gin_account_receive *r){(void)r;return 0;}
enum gin_connect_state gin_account_receive_state(const struct gin_account_receive *r)
{(void)r;return GIN_CONNECT_READY;}
const struct gin_live_view *gin_account_receive_peek(const struct gin_account_receive *r){(void)r;return NULL;}
static struct gin_history_page *live(const struct gin_history_scope *scope,int64_t id,const char *body)
{
 struct gin_history_row row={0};const struct gin_history_row *rows[]={&row};
 struct gin_history_page *p=NULL;
 row.id=id;row.server_time=123;row.network="net";row.channel="Peer";
 row.kind="privmsg";row.sender="sender";row.body=body;row.dm_with="Peer";
 row.dm_present=1;
 assert(gin_history_copy_rows(scope,rows,1,GIN_HISTORY_LIVE,NULL,&p)==GIN_HISTORY_OK);return p;
}
static void reconciliation(const struct gin_history_scope *scope)
{
 int mode;
 for(mode=0;mode<7;mode++) {
  struct gin_account_history_one_input in={0};
  struct gin_account_history_one_result result={0};
  struct gin_account_history_handoff *h=NULL;
  struct gin_history_scope changed=*scope;
  struct gin_history_page *page=live(scope,10,"baseline");
  enum gin_history_code code;
  int marker;
  in.root=(const struct gin_root *)(const void *)&marker;
  in.generation=8;in.window_index=1;
  assert(gin_history_recovery_new(scope,0,50,100,&result.retained)==GIN_HISTORY_OK);
  /* A drained empty REST page plus LIVE establishes an immutable baseline. */
  {struct gin_history_request request={GIN_HISTORY_AFTER,0,50};struct gin_history_page *rest=NULL;
   assert(gin_history_recovery_live(result.retained,page,100)==GIN_HISTORY_OK);
   assert(gin_history_page_decode(scope,&request,(const unsigned char *)"[]",2,&rest)==GIN_HISTORY_OK);
   assert(gin_history_recovery_page(result.retained,rest,101)==GIN_HISTORY_OK);gin_history_page_free(rest);}
  result.code=GIN_HISTORY_OK;result.drained=1;result.generation=7;
  result.binding.root=in.root;result.binding.window_index=in.window_index;
  assert(gin_account_history_handoff_take(&result,7,&h)==GIN_HISTORY_OK);
  current_scope=&changed;current_code=GIN_HISTORY_OK;
  if(mode==2)in.generation=9;
  if(mode==3)in.window_index=0;
  if(mode==4)changed.socket_epoch++;
  if(mode==5)current_code=GIN_HISTORY_ROUTE;
  if(mode==6)h->failed=GIN_HISTORY_CONFLICT;
  code=gin_account_history_handoff_reconcile(h,&in,mode==1?6:7);
  if(mode==0) {
   assert(code==GIN_HISTORY_OK&&h->generation==8);
   assert(gin_account_history_handoff_classify(h,8,page)==GIN_HISTORY_IGNORE);
   assert(gin_account_history_handoff_check(h,&in,1)==GIN_HISTORY_IGNORE);
  } else {
   assert(code==(mode==5?GIN_HISTORY_ROUTE:mode==6?GIN_HISTORY_CONFLICT:GIN_HISTORY_STALE));
   in.window_index=1;in.generation=8;changed=*scope;current_code=GIN_HISTORY_OK;
   assert(h->generation==7&&gin_account_history_handoff_reconcile(h,&in,7)==code);
  }
  gin_history_page_free(page);gin_account_history_handoff_free(h);
 }
 current_scope=NULL;
}
int main(void)
{
 const struct gin_history_scope scope={"https://fixture.invalid","12345678-1234-1234-1234-123456789abc","net","Peer","#","Self",1,1,GIN_RENDER_QUERY,GIN_RENDER_MODE_PLAIN};
 const char json[]="[{\"id\":10,\"server_time\":123,\"network\":\"net\",\"channel\":\"Peer\",\"kind\":\"privmsg\",\"sender\":\"sender\",\"body\":\"same\",\"dm_with\":\"Peer\"}]";
 const struct gin_history_request request={GIN_HISTORY_AFTER,0,50};
 struct gin_account_history_one_result result={0},bad;
 struct gin_account_history_handoff *handoff=NULL;
 struct gin_history_page *rest=NULL,*p;struct gin_history_scope wrong=scope;int i;
 struct gin_account_inventory pending={0};
 assert(gin_history_recovery_new(&scope,0,50,100,&result.retained)==GIN_HISTORY_OK);
 assert(gin_history_page_decode(&scope,&request,(const unsigned char *)json,strlen(json),&rest)==GIN_HISTORY_OK);
 assert(gin_history_recovery_page(result.retained,rest,101)==GIN_HISTORY_OK);
 result.code=GIN_HISTORY_OK;result.drained=1;result.generation=7;
 assert(gin_account_history_handoff_take(&result,8,&handoff)==GIN_HISTORY_STALE&&!handoff&&result.retained);
 for(i=0;i<7;i++) {
  bad=result;
  if(i==0)bad.code=GIN_HISTORY_REMOTE;
  if(i==1)bad.drained=0;
  if(i==2)bad.incomplete=1;
  if(i==3)bad.stopped=1;
  if(i==4)bad.cleanup_failed=1;
  if(i==5)bad.quarantined=1;
  if(i==6)bad.pending=&pending;
  assert(gin_account_history_handoff_take(&bad,7,&handoff)==GIN_HISTORY_INVALID);
  assert(!handoff&&bad.retained==result.retained);
 }
 allocation_fail=1;assert(gin_account_history_handoff_take(&result,7,&handoff)==GIN_HISTORY_NOMEM&&!handoff&&result.retained);allocation_fail=0;
 assert(gin_account_history_handoff_take(&result,7,&handoff)==GIN_HISTORY_OK&&handoff&&!result.retained);
 assert(gin_account_history_handoff_take(&result,7,&handoff)==GIN_HISTORY_INVALID);
 gin_history_page_free(rest);
 p=live(&scope,10,"same");assert(gin_account_history_handoff_classify(handoff,7,p)==GIN_HISTORY_IGNORE);
 assert(gin_account_history_handoff_classify(handoff,8,p)==GIN_HISTORY_STALE);gin_history_page_free(p);
 p=live(&scope,20,"same");assert(gin_account_history_handoff_classify(handoff,7,p)==GIN_HISTORY_OK);gin_history_page_free(p);
 wrong.socket_epoch=2;p=live(&wrong,10,"same");assert(gin_account_history_handoff_classify(handoff,7,p)==GIN_HISTORY_STALE);gin_history_page_free(p);
 p=live(&scope,10,"conflict");assert(gin_account_history_handoff_classify(handoff,7,p)==GIN_HISTORY_CONFLICT);gin_history_page_free(p);
 {struct gin_account_history_one_input invalid={0};
  assert(gin_account_history_handoff_check(handoff,&invalid,1)==GIN_HISTORY_CONFLICT);}
 gin_account_history_handoff_free(handoff);
 reconciliation(&scope);
 puts("PASS immutable recovered-view ownership, unsuccessful transfer refusal, LIVE overlap/conflict/scope/generation");return 0;
}
