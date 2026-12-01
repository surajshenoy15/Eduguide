import sys
import re
import json

from pathlib import Path

root, out = map(Path, sys.argv[1:3])
mode = sys.argv[3]

manifest = out / "manifest.json"

if mode == "rollback":
    for name, existed in json.loads(manifest.read_text()).items():
        path = root / name
        if existed:
            path.write_bytes((out / "backups" / name).read_bytes())
        elif path.exists():
            path.unlink()
    print("FRONTEND_SOURCE_ROLLBACK: PASS")
    sys.exit(0)

changes = {}

changes["frontend/vite.staging.config.mjs"] = r"""
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const target = 'http://127.0.0.1:18085'

const proxy = {
  '/api': { target, changeOrigin: false },
  '/health': { target, changeOrigin: false }
}

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    proxy,
    strictPort: true
  },
  preview: {
    host: '127.0.0.1',
    proxy,
    strictPort: true
  }
})
"""

name = "frontend/src/pages/CareerIntelligence.jsx"
source = (root / name).read_text(encoding="utf-8-sig")

if "function CareerWorkspace()" not in source:

    components = [
        "CareerRoadmap",
        "CareerMarket",
        "CareerOpportunities"
    ]

    for component in components:
        assert source.count(f"<{component}/>") == 1, component

    # Preserve all existing components and their data fetching.

    anchor = "export default function CareerIntelligence(){"
    assert source.count(anchor) == 1

    pattern = (
        r"<CareerRoadmap/>\s*"
        r"<CareerMarket/>\s*"
        r"<CareerOpportunities/>"
    )

    source, count = re.subn(
        pattern,
        "<CareerWorkspace/>",
        source
    )

    assert count == 1, "Career component order changed"

    workspace = r"""
function CareerWorkspace(){
 const [active,setActive]=useState('opportunities')
 const [visited,setVisited]=useState(['opportunities'])

 const views=[
  ['opportunities','Opportunities',Compass,CareerOpportunities],
  ['roadmap','Career roadmap',BrainCircuit,CareerRoadmap],
  ['market','Hiring insights',BookOpen,CareerMarket]
 ]

 function selectView(value){
  setActive(value)
  setVisited(old=>old.includes(value)?old:[...old,value])
 }

 return <section className="eg-career-workspace">
  <div className="eg-career-view-nav"
       role="group" aria-label="Career Intelligence views">
   {views.map(([value,label,Icon])=>
    <button type="button"
     key={value}
     aria-pressed={active===value}
     onClick={()=>selectView(value)}>
     <Icon size={20}/>
     <span>{label}</span>
    </button>
   )}
  </div>

  {views.map(([value,label,Icon,Component])=>
   visited.includes(value)&&
    <div key={value} hidden={active!==value}>
     <Component/>
    </div>
  )}
 </section>
}

"""

    source = source.replace(
        anchor,
        workspace + anchor
    )

    source = source.replace(
        '<main className="eg-public">',
        '<main className="eg-public eg-career-v608">',
        1
    )

    source = (
        "import './career-layout-v608.css'\n"
        + source
    )

changes[name] = source

changes["frontend/src/pages/career-layout-v608.css"] = r"""
.eg-career-v608 > .shell {
  width: min(1240px, calc(100% - 48px));
  margin-inline: auto;
}

.eg-career-v608 .eg-page-heading {
  padding: 48px 0 28px;
}

.eg-career-v608 .eg-page-heading h1 {
  font-size: clamp(30px, 4vw, 48px);
}

.eg-career-workspace {
  margin-bottom: 28px;
  min-width: 0;
}

.eg-career-workspace [hidden] {
  display: none !important;
}

.eg-career-view-nav {
  display: grid;
  grid-template-columns: repeat(3,minmax(0,1fr));
  gap: 12px;
  margin-bottom: 18px;
}

.eg-career-view-nav button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 62px;
  padding: 12px;
  border: 1px solid #dce7df;
  border-radius: 12px;
  color: #294538;
  background: white;
  font: inherit;
  font-weight: 650;
  cursor: pointer;
  transition: background .15s, border-color .15s;
}

.eg-career-view-nav button[aria-pressed="true"] {
  background: #eaf6ef;
  color: #087a4c;
  border-color: #087a4c;
}

.eg-career-v608 .career-hub {
  margin: 0;
  padding: clamp(16px,3vw,28px);
  border-radius: 16px;
  min-width: 0;
  box-shadow: 0 4px 18px rgba(22,52,35,.035);
}

.eg-career-v608 .career-hub-tabs {
  grid-template-columns: repeat(4,minmax(0,1fr));
  gap: 10px;
}

.eg-career-v608 .career-hub-tabs button {
  min-width: 0;
  flex-wrap: wrap;
  padding: 12px;
}

.eg-career-v608 .career-hub-tabs button span {
  overflow-wrap: anywhere;
}

.eg-career-v608 .career-hub-filters {
  grid-template-columns:
    repeat(auto-fit,minmax(min(100%,205px),1fr));
  align-items: end;
  gap: 14px;
}

.eg-career-v608 .career-hub-filters .input,
.eg-career-v608 .career-search {
  min-height: 46px;
  width: 100%;
}

.eg-career-v608 .career-hub-results,
.eg-career-v608 .eg-evidence-grid {
  grid-template-columns:
    repeat(auto-fit,minmax(min(100%,290px),1fr));
  align-items: stretch;
  gap: 16px;
}

.eg-career-v608 .career-result-card,
.eg-career-v608 .eg-evidence-card {
  min-width: 0;
  border-radius: 12px;
  overflow-wrap: anywhere;
  padding: 18px;
}

.eg-career-v608 .career-result-card svg {
  flex-shrink: 0;
}

.eg-career-v608 .career-result-card .eg-source-link {
  overflow-wrap: anywhere;
}

.eg-career-v608 .eg-anchor-nav {
  flex-wrap: wrap;
}

.eg-career-v608 .career-hub-heading {
  flex-wrap: wrap;
}

.eg-career-v608 select {
  max-width: 100%;
}

.eg-career-v608 button:focus-visible,
.eg-career-v608 a:focus-visible,
.eg-career-v608 select:focus-visible {
  outline: 2px solid #087a4c;
  outline-offset: 3px;
}

@media(max-width:850px) {
  .eg-career-v608 .career-hub-tabs {
    grid-template-columns: repeat(2,minmax(0,1fr));
  }
}

@media(max-width:640px) {
  .eg-career-v608 > .shell {
    width: calc(100% - 28px);
  }

  .eg-career-view-nav {
    gap: 6px;
  }

  .eg-career-view-nav button {
    flex-direction: column;
    font-size: 12px;
    padding: 10px 4px;
    min-height: 72px;
  }

  .eg-career-v608 .career-hub-results,
  .eg-career-v608 .eg-evidence-grid {
    grid-template-columns: minmax(0,1fr);
  }

  .eg-career-v608 .eg-page-heading {
    padding: 30px 0 24px;
  }
}

@media(prefers-reduced-motion:reduce) {
  .eg-career-v608 * {
    transition: none !important;
  }
}
"""

records = {}

for name, source in changes.items():
    path = root / name
    records[name] = path.exists()

    if path.exists():
        backup = out / "backups" / name
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(path.read_bytes())

manifest.write_text(json.dumps(records),encoding="utf-8")

for name, source in changes.items():
    path = root / name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.encode("utf-8"))
    print("UPDATED:",name)

print("FRONTEND_REPAIR_SOURCE: PASS")
