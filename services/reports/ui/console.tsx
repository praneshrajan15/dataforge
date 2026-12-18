import { useEffect, useState, useRef, type ReactNode } from "react"

type Feed = { alias:string,scope:string,revoked:boolean,cadence:number|null,automatic:boolean,result:string|null,
  stale:boolean|null,progress:{sequence:number,remaining:number,releases:number,valid_until:string|null,pending:boolean}|null,
  action:string|null, pending:string|null,finished:string|null,queued:string|null, attempts:number|null,overdue:boolean|null }
type Event = { scope:string|null,at:string,action:string, actor:string, request:string|null }
type Snapshot = { roles:string[],paused:boolean,feeds:Feed[],events:Event[] }
export type Call = (path:string, body?:object)=>Promise<Snapshot>

export function Frame({children,logout}:{children:ReactNode,logout?:()=>void}){
  return <><header><div><svg viewBox="0 0 36 36" aria-hidden="true" width="30" height="30">
    <path fill="#b6ead0" d="M2 4h17l14 9H16zM2 15h12l13 8H15zM2 25h10l10 7H12z"/></svg>
    DataForge <span>Report operations</span>{logout && <button onClick={logout}>Sign out</button>}</div></header>
    <main>{children}</main></>
}
const meanings: Record<string,[string,string]>={
  shadow:["Shadow mode","The runner inspected the proposed release. Review its mandate and proposed changes locally before activation."],
  delivered:["Delivery verified","The PostgreSQL view matched the approved version and every expected value. This check cannot detect a revision missing from the source."],
  recovered:["Recovery verified","The runner observed the restored edition in storage and at the reader."],
  replayed:["Import verified","The reader caught up to the authorized CSV. The stored file stayed unchanged."],
  unchanged:["Matches the approved result","The consumer matches the calculation from the supplied evidence. No change was needed."],
  drift:["Different result","Check the live CSV and the consumer version against the last local receipt before taking action."],
  held:["Review required","Inspect the local contract, authority and input coverage. Some steps may have committed."],
  unresolved:["Delivery pending","The runner has unfinished work. Check the local journal before resuming."],
  interrupted:["Runner interrupted","The lease expired. The next runner must reconcile the existing operation."],
  queued:["Queued","Waiting for the assigned runner to poll."],
  working:["In progress","The runner holds a current lease. Delivery is still unconfirmed."],
  cancelled:["Cancelled","Check both destinations before requesting more work. A previous write may already have committed."],
  revoked:["Revoked","This enrollment is closed. Use a new scope to reconnect."],
  overdue:["Check overdue","The last reading has aged beyond the selected interval. Check the runner and request another reading."],
  stale:["Evidence expired","The last successful check is too old or its mandate has expired. Check the issuer and the local grant."],
  new:["Awaiting first check","Request a read-only check to establish what the consumer receives."]
}
const verified=["delivered","replayed","recovered","unchanged"]
const needs=["drift","held","unresolved","interrupted","overdue","cancelled","stale"]
const state=(f:Feed)=>f.revoked ? "revoked": f.pending || (f.stale && verified.includes(f.result||"") ? "stale": f.overdue ? "overdue" : f.result || "new")
const time=(value:string|null)=>value ? new Date(value).toLocaleString():"No observation yet"
const label=(s:string)=>s.replaceAll("_"," ")
const tone=(s:string)=>verified.includes(s)?"good":needs.includes(s)?"attention":"neutral"

export function Console({call,logout}:{call:Call,logout:()=>void}){
  const [data,setData]=useState<Snapshot>()
  const [chosen,choose]=useState("")
  const [error,setError]=useState("")
  const [busy,pending]=useState(false)
  const version=useRef(0)
  async function refresh(){
    const check=++version.current
    try{
      const response=await call("status")
      if(check===version.current){setData(response);setError("")}
    }catch{
      if(check===version.current){setData(undefined);setError("Status is unavailable. Check your access and connection.")}
    }
  }
  useEffect(()=>{
    void refresh()
    const timer=setInterval(refresh,15000)
    return ()=>{clearInterval(timer);version.current++}
  },[call])
  async function send(path:string,body:object,message?:string){
    if(busy || (message && !window.confirm(message))) return
    pending(true)
    try{await call(path,body);await refresh()}
    catch{await refresh();setError("Request unconfirmed. Check the activity log before trying again.")}
    finally{pending(false)}
  }
  const admin=data?.roles.includes("Report.Admin")
  const steward=admin||data?.roles.includes("Report.Steward")
  const editor=steward||data?.roles.includes("Report.Editor")
  const feeds=data?.feeds||[]
  const f=feeds.find(v=>v.scope===chosen)||feeds.find(v=>needs.includes(state(v)))||feeds[0]
  const s=f && state(f)
  const enabled=editor && !busy && !data?.paused && !f?.pending && !f?.revoked
  function request(action:string){
    void send(f.scope+"/request",{action,request:crypto.randomUUID()},action==="reconcile"?
      "Allow the assigned runner to execute or resume the locally approved revision for "+label(f.alias)+"?":undefined)
  }
  return <Frame logout={logout}>
    <div className="heading"><div><small>OPERATIONS</small><h1>Reports</h1></div>
      <button disabled={busy} onClick={refresh}>Refresh</button>
      {data && (data.paused? admin:steward) && <button className="outline" disabled={busy}
        onClick={()=>send("pause",{paused:!data.paused},data.paused?
          "Resume polling? Cancelled requests will stay closed.":"Pause all runners and cancel outstanding jobs? In-flight writes may finish.")}>
        {data.paused?"Resume all":"Pause all"}</button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Checking current deliveries…</p>}
    {data && <>
      {data.paused && <p className="notice" role="status">Operations paused. An administrator can resume polling.</p>}
      <div className="metrics" aria-live="polite">
        <span><b>{feeds.filter(v=>!v.revoked).length}</b> Enrolled</span>
        <span><b>{feeds.filter(v=>verified.includes(state(v))).length}</b> Last check verified</span>
        <span><b>{feeds.filter(v=>needs.includes(state(v))).length}</b> Need attention</span>
      </div>
      {f ? <div className="work">
        <nav aria-label="Feeds">{feeds.map(v=><button key={v.scope} aria-pressed={v.scope===f.scope}
          onClick={()=>choose(v.scope)}>{label(v.alias)}<span className={tone(state(v))}>{meanings[state(v)][0]}</span></button>)}</nav>
        <article>
          <small>REPORT / {label(f.alias)}</small>
          <h2 className={tone(s)}>{meanings[s][0]}</h2>
          <p>{meanings[s][1]}</p>
          <dl><dt>Last request</dt><dd>{f.action || "None"} {f.queued && " · "+time(f.queued)}</dd>
            <dt>Finished</dt><dd>{time(f.finished)}</dd>
            <dt>Check interval</dt><dd>{f.cadence?f.cadence+" seconds":"On request"}</dd>
            <dt>Schedule</dt><dd>{f.automatic?"Follow signed releases within the local mandate":f.cadence?"Verification only":"Manual requests"}</dd>
            {f.progress && <>
              <dt>Last verified release</dt><dd>{f.progress.sequence || "Awaiting first release"}</dd>
              <dt>Authority left</dt><dd>{f.progress.remaining} cell edits · {f.progress.releases} releases</dd>
              {f.progress.valid_until && <><dt>Valid until</dt><dd>{time(f.progress.valid_until)}</dd></>}
            </>}
            <dt>Evidence</dt><dd>Retained locally under customer policy</dd></dl>
          {f.progress?.pending && <p className="notice">An earlier operation is unresolved. Inspect the runner journal before retrying.</p>}
          {f.progress && (!f.progress.remaining || !f.progress.releases) && <p className="notice">The standing allowance has reached its limit. A steward needs to review the next grant.</p>}
          {editor && !f.revoked && <div className="actions">
            <button className="primary" disabled={!enabled} onClick={()=>request("verify")}>Check delivery</button>
            <button disabled={!enabled} onClick={()=>request("reconcile")}>Run approved revision</button>
          </div>}
          <details><summary>Enrollment and recovery</summary><code>{f.scope}</code>
            <p>Inspect the transaction on the assigned runner. Recovery needs separate local approval. Verify delivery again after recovery.</p>
            {steward && !f.revoked && <button className="danger" disabled={busy}
              onClick={()=>send(f.scope+"/revoke",{},"Revoke this enrollment permanently and cancel its open jobs?")}>Revoke enrollment</button>}
          </details>
        </article></div> : <article><h2>Connect your first runner</h2><p>Check the original CSV and consumer on the runner. Pair its local scope with the assigned workload identity below. New feeds start in shadow mode.</p></article>}
      {admin && <details className="box"><summary>Enroll a runner</summary><form onSubmit={e=>{
        e.preventDefault()
        const input=Object.fromEntries(new FormData(e.currentTarget))
        const automatic=input.automatic==="on"
        void send("enroll",{...input,automatic,cadence:Number(input.cadence)||null},automatic?
          "Schedule checks and repairs under the runner’s local mandate? A connected runner stays in shadow until local activation.":
          "Pair this scope with the specified workload identity?")
      }}>
        <label>Report alias<input name="alias" pattern="[a-z][a-z0-9_]{0,62}" required/></label>
        <label>Local scope ID<input name="scope" required/></label>
        <label>Runner object ID<input name="runner" required/></label>
        <label>Runner client ID<input name="client" required/></label>
        <label>Optional check interval in seconds<input name="cadence" type="number" min="60" max="86400"/></label>
        <label className="follow"><input name="automatic" type="checkbox"
          onChange={e=>{const interval=e.currentTarget.form?.elements.namedItem("cadence")
            if(interval instanceof HTMLInputElement)interval.required=e.currentTarget.checked}}/>
          Follow signed releases and run locally authorized repairs at this interval</label>
        <button disabled={busy}>Enroll</button>
      </form></details>}
      <section><h2>Recent activity</h2>
        <ol>{data.events.filter(v=>!v.scope||v.scope===f?.scope).slice(0,12).map((e,i)=>
          <li key={e.at+i}><time>{time(e.at)}</time><strong>{label(e.action)}</strong>
          <details><summary>Actor and request</summary><code>{e.actor}</code><code>{e.request}</code></details></li>)}</ol>
      </section>
    </>}
  </Frame>
}
