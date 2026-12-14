// The branch groups the report understands (backend: predictions/branch_families.py). They are built in so
// the list opens at once; the server then says which ones have seats for the chosen category and round.
const B = (value, label, short, keywords) => ({value, label, short, keywords})

const ALL = [
  B('COMPUTER SCIENCE (CS GROUP)', 'Computer Science (CS)', 'Computer Science', 'CS CSE ISE IT Information Science Technology Cyber Security Cloud Blockchain Software'),
  B('ARTIFICIAL INTELLIGENCE AND MACHINE LEARNING (AI GROUP)', 'Artificial Intelligence & Machine Learning (AI & ML)', 'AI & ML', 'AI ML AIML AIDS DS Data Science Analytics'),
  B('ELECTRONICS AND COMMUNICATION (GROUP)', 'Electronics & Communication (ECE)', 'ECE', 'EC ECE VLSI Embedded Telecommunication Instrumentation Semiconductor'),
  B('ELECTRICAL AND ELECTRONICS (GROUP)', 'Electrical & Electronics (EEE)', 'EEE', 'EE EEE Power'),
  B('MECHANICAL ENGINEERING (GROUP)', 'Mechanical Engineering', 'Mechanical', 'ME MECH Thermal'),
  B('CIVIL ENGINEERING (GROUP)', 'Civil Engineering', 'Civil', 'CV CE Construction Structural'),
  B('ROBOTICS AND MECHATRONICS (GROUP)', 'Robotics & Mechatronics', 'Robotics', 'RA Automation'),
  B('AUTOMOBILE ENGINEERING (GROUP)', 'Automobile Engineering', 'Automobile', 'AU Automotive'),
  B('AERONAUTICAL AND AEROSPACE (GROUP)', 'Aeronautical & Aerospace Engineering', 'Aerospace', 'AE AERO Aviation'),
  B('INDUSTRIAL AND PRODUCTION (GROUP)', 'Industrial & Production Engineering', 'Industrial', 'IP IEM Manufacturing Management'),
]
export const MAX_BRANCHES = 2
export const branchInfo = value => ALL.find(b => b.value === value) || {value, label: value, short: value}

/** `open` is the server's list for this category and round, or null while it is still on its way. */
export function branchOptions(exam, open) {
  const list = ALL.filter(b => exam !== 'COMEDK' || !b.value.startsWith('AERONAUTICAL'))
  if (!open) return list
  const extra = open.filter(o => !ALL.some(b => b.value === o.value)).map(o => B(o.value, o.label, o.label, ''))
  return [...ALL.filter(b => list.includes(b) || open.some(o => o.value === b.value)), ...extra]
    .map(b => (open.some(o => o.value === b.value) ? b : {...b, disabled: true, note: 'No seats for this category and round'}))
}
