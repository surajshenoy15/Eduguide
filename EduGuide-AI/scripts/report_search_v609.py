import sys
from pathlib import Path

root, out = map(Path, sys.argv[1:3])

path = root / "frontend/src/pages/Reports.jsx"

original = path.read_bytes()
source = original.decode("utf-8-sig")

if "EG_REPORT_SEARCH_V609" in source:
    print("REPORT_SEARCH_ALREADY_INSTALLED")
    sys.exit(0)

def replace(old, new):
    global source
    assert source.count(old) == 1, old
    source = source.replace(old, new, 1)

replace(
    "export default function Report(){",
    """export default function Report(){
 const [collegeQuery,setCollegeQuery]=useState('')
"""
)

replace(
    "const result=report.result||{},items=result.recommendations||[]",
    """const result=report.result||{},items=result.recommendations||[]

 // EG_REPORT_SEARCH_V609
 const normalizeSearch=value=>String(value||'')
  .toLowerCase().replace(/[^a-z0-9]/g,'')

 const query=normalizeSearch(collegeQuery)

 const filteredItems=items.filter(x=>{
  if(!query)return true

  const name=String(x.college||'')
  const acronym=name.split(/[^a-zA-Z0-9]+/)
   .filter(Boolean).map(word=>word[0]).join('')

  const searchable=[
   name,
   acronym,
   x.college_code,
   x.branch,
   x.canonical_branch_label,
   x.branch_code,
   x.city
  ]

  return searchable.some(value=>
   normalizeSearch(value).includes(query)
  )
 })
"""
)

replace(
    '<h2>Colleges and branches</h2>',
    """<h2>Colleges and branches</h2>
    <div style={{margin:'16px 0'}}>
     <label htmlFor="college-search">
      Search your college recommendations
     </label>
     <input
      id="college-search"
      className="input"
      type="search"
      value={collegeQuery}
      onChange={e=>setCollegeQuery(e.target.value)}
      placeholder="Search college name or code..."
      style={{width:'100%',marginTop:8}}
     />
     <p role="status">
      Showing {filteredItems.length} of {items.length} report programmes
     </p>
     {collegeQuery&&
      <button type="button" className="btn btn-outline"
       onClick={()=>setCollegeQuery('')}>
       Clear search
      </button>}
     {query&&filteredItems.length===0&&
      <p>No matching college in this saved report.
       Check the selected branch, category and round.</p>}
    </div>"""
)

replace(
    "(showAll?items:items.slice(0,7)).map",
    "((showAll||query)?filteredItems:filteredItems.slice(0,7)).map"
)

replace(
    "{items.length>7&&",
    "{!query&&filteredItems.length>7&&"
)

(out / "Reports.before.jsx").write_bytes(original)

path.write_bytes(source.encode("utf-8"))

print("COLLEGE_SEARCH: INSTALLED")
print("COLLEGE_CODE_SEARCH: INSTALLED")
print("SAVED_REPORTS_MODIFIED: NO")
