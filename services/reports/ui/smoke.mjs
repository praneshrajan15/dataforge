import { build } from "esbuild"
import { chromium } from "playwright-core"
import { strict as assert } from "node:assert"
import fs from "node:fs"

const bundle=await build({stdin:{contents:`
import {createRoot} from "react-dom/client"
import {Console} from "./console"
const feed={alias:"weekly_claims",scope:"scoped",result:"delivered",action:"verify",finished:"2026-09-25T10:00:00Z"}
const data={paused:false,roles:["Report.Observer"],events:[],feeds:[feed,{...feed,alias:"audience",scope:"other",overdue:true},
  {...feed,alias:"expired_release",scope:"later",stale:true,automatic:true,progress:{sequence:52,remaining:9,releases:0,pending:false,valid_until:"2026-09-26T10:00:00Z"}}]}
createRoot(document.getElementById("root")).render(<Console call={async()=>data} logout={()=>{}}/>)
`,resolveDir:process.cwd(),loader:"tsx"},bundle:true,write:false,jsx:"automatic"})
const browser=await chromium.launch({channel:"chrome", headless:true})
try {
  for(const width of [390,1280]){
    const page=await browser.newPage({viewport:{width,height:900}})
    await page.setContent('<html lang="en"><head><title>Report operations</title></head><body><div id="root"></div></body></html>')
    await page.addStyleTag({content:fs.readFileSync("screen.css","utf8")})
    await page.addScriptTag({content:bundle.outputFiles[0].text})
    await page.getByRole("heading",{name:"Check overdue"}).waitFor()
    await page.getByRole("button",{name:/weekly claims/i}).click()
    await page.getByRole("heading",{name:"Delivery verified"}).waitFor()
    await page.getByText(/cannot detect a revision missing from the source/).waitFor()
    await page.getByRole("button",{name:/expired release/i}).click()
    await page.getByRole("heading",{name:"Evidence expired"}).waitFor()
    await page.getByText("9 cell edits · 0 releases").waitFor()
    assert.equal(await page.getByRole("button",{name:/Run approved|Pause all|Revoke enrollment/}).count(),0)
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false)
    await page.addScriptTag({path:"node_modules/axe-core/axe.min.js"})
    const problems=await page.evaluate(async()=>(await axe.run()).violations.map(v=>[v.id,v.impact,v.nodes.map(n=>n.target)]))
    assert.deepEqual(problems,[])
    await page.close()
  }
} finally {await browser.close()}
