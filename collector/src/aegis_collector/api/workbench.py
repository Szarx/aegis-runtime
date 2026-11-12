"""Reviewer-only action investigation without business execution or raw arguments."""
from typing import Annotated, Literal
from fastapi import Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator
from starlette.concurrency import run_in_threadpool
from ..storage import StorageError
from ..storage.approvals import ApprovalConflict, ApprovalMissing

HEX=r'^[0-9a-f]{32}$'
IDENTIFIER=r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$'


class Reconciliation(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    request_id: StrictStr=Field(pattern=HEX)
    expected_revision: StrictInt=Field(ge=0,le=99)
    conclusion: Literal['verified_completed','verified_failed','inconclusive']
    evidence: StrictStr=Field(min_length=10,max_length=1000)

    @model_validator(mode='after')
    def valid(self):
        if self.request_id=='0'*32 or not self.evidence.strip() or any(ord(c)<32 or ord(c)==127 for c in self.evidence):
            raise ValueError('invalid verification summary')
        return self


def install_routes(app,store,reviewer,body):
    from .app import json_error
    from .models import ApiError
    errors={code:{'model':ApiError} for code in (400,401,404,409,413,415,503,'4XX')}
    def read(operation,*args,**kwargs):
        try:return operation(*args,**kwargs)
        except ApprovalMissing:return json_error(404,'action not found')
        except ApprovalConflict:return json_error(409,'action changed; refresh before verification')
        except StorageError:return json_error(503,'storage unavailable')

    @app.get('/api/v1/reviewed-actions/workbench',responses=errors)
    def listing(limit: Annotated[int,Query(ge=1,le=100)]=20,offset: Annotated[int,Query(ge=0,le=10000)]=0,
                action_id: Annotated[str|None,Query(pattern=HEX)]=None,
                subject: Annotated[str|None,Query(pattern=IDENTIFIER)]=None,
                tool: Annotated[str|None,Query(pattern=IDENTIFIER)]=None,
                execution_state: Literal['available','claimed','completed','failed']|None=None):
        if action_id=='0'*32:return json_error(400,'invalid action ID')
        return read(store.list_actions,limit=limit,offset=offset,action_id=action_id,subject=subject,tool=tool,execution_state=execution_state)

    @app.get('/api/v1/reviewed-actions/workbench/{action_id}',responses=errors)
    def detail(action_id: Annotated[str,Path(pattern=HEX)]):
        return read(store.action_evidence,action_id)

    @app.post('/api/v1/reviewed-actions/workbench/{action_id}/reconciliations',responses=errors,openapi_extra={
        'requestBody':{'required':True,'content':{'application/json':{'schema':Reconciliation.model_json_schema()}}}})
    async def append(request:Request,action_id: Annotated[str,Path(pattern=HEX)]):
        value=await body(request,Reconciliation)
        if not isinstance(value,Reconciliation):return value
        return await run_in_threadpool(read,store.reconcile_action,action_id,value.model_dump(),reviewer)
