import { PublicClientApplication } from "@azure/msal-browser"
import { createRoot } from "react-dom/client"
import { Console, Frame, type Call } from "./console"
import "./screen.css"

const root = createRoot(document.getElementById("root")!)
async function start() {
  const {tenant, browser, audience} = await (await fetch("/api/session")).json()
  const scopes = ["api://" + audience + "/Reports.Access"]
  const auth = new PublicClientApplication({
    auth: {clientId:browser, authority:"https://login.microsoftonline.com/" + tenant,
      redirectUri:location.origin + "/auth.html"},
    cache:{cacheLocation:"memoryStorage"}
  })
  await auth.initialize()
  function signIn(error?: string) {
    root.render(<Frame><article className="welcome">
      <small>REPORT OPERATIONS</small>
      <h1>Check what reached your readers.</h1>
      <p>Sign in with your organization to review deliveries and check reports. Report rows and repair evidence stay with your runner.</p>
      {error && <p role="alert">{error}</p>}
      <button className="primary" onClick={login}>Sign in with Microsoft</button>
    </article></Frame>)
  }
  async function login() {
    try {
      const {account} = await auth.loginPopup({scopes})
      if (!account || account.tenantId !== tenant) throw Error()
      const call: Call = async (path, body) => {
        const {accessToken} = await auth.acquireTokenSilent({scopes,account})
        const res = await fetch("/api/" + path,{
          method:body ? "POST":"GET", credentials:"omit",redirect:"error", cache:"no-store",
          headers:{Authorization:"Bearer " + accessToken,"Content-Type":"application/json"},
          body:body ? JSON.stringify(body):undefined
        })
        if(!res.ok) throw Error(String(res.status))
        return res.json()
      }
      const logout=()=>{void auth.logoutRedirect({account,postLogoutRedirectUri:location.origin})}
      root.render(<Console call={call} logout={logout}/>)
    } catch {signIn("Sign-in was interrupted or the account belongs to a different organization.")}
  }
  signIn()
}
start().catch(()=>root.render(<Frame><p role="alert">Sign-in configuration is unavailable. Check the service and reload.</p></Frame>))
