"""Human business verification is append-only evidence, never execution authority."""
from psycopg import sql
from .approvals import ApprovalConflict

FIELDS = ('action_id','subject','tool','permission','summary','trace_id','span_id',
          'status','created_at','expires_at','decided_at','reviewer','tool_revision',
          'execution_state','executor','claimed_at','finished_at')


class ActionWorkbenchStore:
    @property
    def _reconciliations(self):
        return sql.SQL('{}.action_reconciliations').format(sql.Identifier(self.schema))

    def list_actions(self, *, limit=20, offset=0, action_id=None, subject=None, tool=None, execution_state=None):
        clauses=[];params=[]
        for name,value in [('a.action_id',action_id),('a.subject',subject),('a.tool',tool),('r.execution_state',execution_state)]:
            if value is not None:
                clauses.append(sql.SQL(name+'=%s'));params.append(value)
        where=sql.SQL('WHERE ')+sql.SQL(' AND ').join(clauses) if clauses else sql.SQL('')
        with self.connection(readonly=True) as connection:
            total=connection.execute(sql.SQL('SELECT count(*) AS total FROM {} a JOIN {} r USING(action_id) ').format(self._approvals,self._reviewed)+where,params).fetchone()['total']
            rows=connection.execute(self._reviewed_select(where+sql.SQL(' ORDER BY created_at DESC, action_id LIMIT %s OFFSET %s')),[*params,limit,offset]).fetchall()
            return dict(items=[{key:row[key] for key in FIELDS} for row in rows],total=total,limit=limit,offset=offset)

    def action_evidence(self, action_id):
        with self.connection(readonly=True) as connection:
            # Read a consistent snapshot of original authority and manual history.
            row=connection.execute(self._reviewed_select(sql.SQL('WHERE a.action_id=%s')),[action_id]).fetchone()
            if row is None:
                from .approvals import ApprovalMissing
                raise ApprovalMissing()
            history=connection.execute(sql.SQL('SELECT * FROM {} WHERE action_id=%s ORDER BY revision').format(self._reconciliations),[action_id]).fetchall()
            events=connection.execute(sql.SQL("SELECT trace_id,span_id,start_time_ns,end_time_ns,attributes FROM {} WHERE attributes->>'aegis.action.id'=%s AND attributes->>'aegis.mapping.version' IN ('aegis.governance.v1','aegis.governance.v2') AND operation='execute_tool' AND kind='INTERNAL' ORDER BY start_time_ns,trace_id,span_id LIMIT 101").format(self._table),[action_id]).fetchall()
            evidence=[]
            for event in events[:100]:
                attrs=event['attributes']
                evidence.append(dict(trace_id=event['trace_id'],span_id=event['span_id'],
                    started_ns=str(event['start_time_ns']),ended_ns=str(event['end_time_ns']),
                    outcome=attrs.get('aegis.action.outcome'),effect=attrs.get('aegis.decision.effect')))
            facts={key:row[key] for key in FIELDS}
            terminal={'verified_completed':'completed','verified_failed':'failed'}
            conclusions={terminal[h['conclusion']] for h in history if h['conclusion'] in terminal}
            conflict=len(conclusions)>1 or (row['execution_state'] in ('completed','failed') and any(c!=row['execution_state'] for c in conclusions))
            return dict(action=facts,history=history,revision=len(history),events=evidence,events_truncated=len(events)>100,
                        conflict=conflict,observed_at=connection.execute('SELECT clock_timestamp() AS now').fetchone()['now'])

    def reconcile_action(self, action_id, data, reviewer):
        with self.connection() as connection:
            self._locked_reviewed(connection,action_id)
            prior=connection.execute(sql.SQL('SELECT * FROM {} WHERE action_id=%s AND request_id=%s').format(self._reconciliations),[action_id,data['request_id']]).fetchone()
            if prior:
                if any(prior[key]!=data[key] for key in ('conclusion','evidence')) or prior['reviewer']!=reviewer or prior['revision']!=data['expected_revision']+1:
                    raise ApprovalConflict()
                return prior
            revision=connection.execute(sql.SQL('SELECT count(*) AS n FROM {} WHERE action_id=%s').format(self._reconciliations),[action_id]).fetchone()['n']
            if revision!=data['expected_revision'] or revision>=100:
                raise ApprovalConflict()
            return connection.execute(sql.SQL('INSERT INTO {} (action_id,revision,request_id,conclusion,evidence,reviewer) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *').format(self._reconciliations),
                [action_id,revision+1,data['request_id'],data['conclusion'],data['evidence'],reviewer]).fetchone()
