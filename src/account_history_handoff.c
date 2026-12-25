#include "account_history_handoff.h"
#include "history_values.h"
#include <stdlib.h>
struct gin_account_history_handoff {
 struct gin_history_recovery *recovery;
 uint64_t generation,last_ms;
 struct gin_account_history_one_binding binding;
 enum gin_history_code failed;
};
enum gin_history_code gin_account_history_handoff_take(
 struct gin_account_history_one_result *result, uint64_t generation,
 struct gin_account_history_handoff **out)
{
 struct gin_account_history_handoff *h;
 const struct gin_history_page *view;
 const struct gin_history_scope *scope;
 if(!result || !generation || !out || *out || result->code!=GIN_HISTORY_OK ||
    !result->drained || result->incomplete || result->stopped ||
    result->pending || result->cleanup_failed || result->quarantined || !result->retained)
  return GIN_HISTORY_INVALID;
 if(result->generation!=generation) return GIN_HISTORY_STALE;
 view=gin_history_recovery_view(result->retained);scope=gin_history_page_scope(view);
 if(gin_history_recovery_status(result->retained).state!=GIN_HISTORY_VISIBLE_DRAINED ||
    gin_history_page_source(view)!=GIN_HISTORY_MERGED || !scope ||
    scope->role!=GIN_RENDER_QUERY || scope->encryption!=GIN_RENDER_MODE_PLAIN)
  return GIN_HISTORY_INVALID;
 h=malloc(sizeof(*h));if(!h) return GIN_HISTORY_NOMEM;
 h->recovery=result->retained;h->generation=generation;h->last_ms=result->checked_ms;
 h->binding=result->binding;h->failed=GIN_HISTORY_OK;
 result->retained=NULL;*out=h;return GIN_HISTORY_OK;
}
static int live_route_matches(const struct gin_account_history_handoff *h, const struct gin_history_scope *current)
{
    if (!h || !current) {
        return 0;
    }

    const struct gin_history_scope *old = gin_history_page_scope(gin_history_recovery_view(h->recovery));
    if (!old) {
        return 0;
    }

    if (!h->binding.receiver || !h->binding.registry) {
        return gin_history_scope_equal(old, current);
    }

    const struct gin_account_registry_scope *s = gin_account_registry_scope(h->binding.registry);
    if (!s || s->epoch == 0 || s->epoch < old->socket_epoch || s->epoch != gin_account_receive_epoch(h->binding.receiver)) {
        return 0;
    }

    struct gin_history_scope expected = *old;
    expected.socket_epoch = s->epoch;

    return gin_history_scope_equal(&expected, current);
}
enum gin_history_code gin_account_history_handoff_classify(
 struct gin_account_history_handoff *h, uint64_t generation,
 const struct gin_history_page *page)
{
 const struct gin_history_page *view;
 const struct gin_history_row *row;
 size_t i;
 if(!h || !page || gin_history_page_source(page)!=GIN_HISTORY_LIVE ||
    gin_history_page_count(page)!=1) return GIN_HISTORY_INVALID;
 if(h->failed!=GIN_HISTORY_OK) return h->failed;
 view=gin_history_recovery_view(h->recovery);
 if(generation!=h->generation ||
    !live_route_matches(h,gin_history_page_scope(page)))
  return GIN_HISTORY_STALE;
 row=gin_history_page_row(page,0);
 if(!row || row->id<=0) return GIN_HISTORY_INVALID;
 for(i=0;i<gin_history_page_count(view);i++) {
  const struct gin_history_row *old=gin_history_page_row(view,i);
  if(old->id==row->id) {
   if(gin_history_row_equal(old,row)) return GIN_HISTORY_IGNORE;
   h->failed=GIN_HISTORY_CONFLICT;return h->failed;
  }
 }
 return GIN_HISTORY_OK;
}
enum gin_history_code gin_account_history_handoff_check(struct gin_account_history_handoff *h,
 const struct gin_account_history_one_input *in,int input_ready)
{
 struct gin_history_scope scope;enum gin_history_code code;
 if(!h||!in||(input_ready!=0&&input_ready!=1)) return GIN_HISTORY_INVALID;
 if(h->failed!=GIN_HISTORY_OK) return h->failed;
 if(!h->binding.root) return GIN_HISTORY_INVALID;
 if(in->root!=h->binding.root||in->sinks!=h->binding.sinks||in->plan!=h->binding.plan||
    in->receiver!=h->binding.receiver||in->dispatcher!=h->binding.dispatcher||
    in->output!=h->binding.output||in->registry!=h->binding.registry||
    in->window_index!=h->binding.window_index||in->generation!=h->generation) {
  h->failed=GIN_HISTORY_STALE;return h->failed;
 }
 code=gin_account_history_one_current(in,&h->last_ms,&scope);
 if(code==GIN_HISTORY_OK&&!live_route_matches(h,&scope)) code=GIN_HISTORY_STALE;
 if(code!=GIN_HISTORY_OK){h->failed=code;return code;}
 if(input_ready&&(gin_account_receive_state(in->receiver)!=GIN_CONNECT_READY||
    !gin_account_receive_drained(in->receiver)||gin_account_receive_peek(in->receiver)))
  return GIN_HISTORY_IGNORE;
 return GIN_HISTORY_OK;
}
enum gin_history_code gin_account_history_handoff_reconcile(struct gin_account_history_handoff *h,
 const struct gin_account_history_one_input *in,uint64_t previous)
{
 struct gin_history_scope scope;enum gin_history_code code;
 if(!h||!in) return GIN_HISTORY_INVALID;
 if(h->failed!=GIN_HISTORY_OK) return h->failed;
 if(previous!=h->generation || previous==UINT64_MAX || in->generation!=previous+1u ||
    in->root!=h->binding.root || in->sinks!=h->binding.sinks || in->plan!=h->binding.plan ||
    in->receiver!=h->binding.receiver || in->dispatcher!=h->binding.dispatcher ||
    in->output!=h->binding.output || in->registry!=h->binding.registry ||
    in->window_index!=h->binding.window_index) {h->failed=GIN_HISTORY_STALE;return h->failed;}
 code=gin_account_history_one_current(in,&h->last_ms,&scope);
 if(code==GIN_HISTORY_OK && !live_route_matches(h,&scope)) code=GIN_HISTORY_STALE;
 if(code!=GIN_HISTORY_OK) {h->failed=code;return code;}
 h->generation=in->generation;return GIN_HISTORY_OK;
}
void gin_account_history_handoff_free(struct gin_account_history_handoff *h)
{ if(h){gin_history_recovery_free(h->recovery);free(h);} }
