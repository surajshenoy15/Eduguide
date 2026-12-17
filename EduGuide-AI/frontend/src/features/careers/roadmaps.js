// Four-year roadmaps for engineering students in India. Each year: what to learn, one thing to build, and the
// milestone that shows you are on track. `domain` matches the live jobs feed, so the page can show which of these
// skills employers are asking for right now.
const R = (key, title, domain, branches, roles, years) => ({key, title, domain, branches, roles, years})
const Y = (label, focus, learn, build, milestone) => ({label, focus, learn, build, milestone})

export const ROADMAPS = [
  R('software', 'Software development', 'Software Engineering', 'CSE, ISE, AI & ML', ['Software engineer (graduate)', 'Backend developer', 'Frontend developer', 'QA / SDET'], [
    Y('Year 1', 'Programming basics', ['Python or C', 'Problem solving', 'Git and GitHub', 'Linux command line'], 'A command-line app, such as an expense tracker', '100 solved problems and a public GitHub profile'),
    Y('Year 2', 'Computer science core', ['Data structures and algorithms', 'Java or C++', 'SQL and databases', 'OOP'], 'A web app with login and a database', 'Comfortable with arrays, trees, graphs and SQL joins'),
    Y('Year 3', 'Build real software', ['JavaScript and React', 'REST APIs', 'Operating systems and networks', 'System design basics'], 'A full-stack project used by real people', 'A summer internship'),
    Y('Year 4', 'Get hired', ['Interview DSA practice', 'Cloud basics (AWS or Azure)', 'Testing', 'Resume and mock interviews'], 'Contribute to an open-source project', 'Campus and off-campus applications'),
  ]),
  R('ai', 'AI and machine learning', 'Artificial Intelligence', 'AI & ML, CSE, Data Science', ['ML engineer (graduate)', 'Data analyst', 'AI application developer', 'Research assistant'], [
    Y('Year 1', 'Maths and Python', ['Python', 'Linear algebra', 'Probability and statistics', 'NumPy and pandas'], 'Analyse a public dataset in a notebook', 'Comfortable with Python and basic statistics'),
    Y('Year 2', 'Machine learning', ['Scikit-learn', 'Regression and classification', 'Data structures and algorithms', 'SQL'], 'A prediction model with a clear write-up', 'Two Kaggle notebooks or competitions'),
    Y('Year 3', 'Deep learning', ['PyTorch or TensorFlow', 'Neural networks and CNNs', 'NLP and LLM basics', 'Model evaluation'], 'An image or text model deployed as a small web app', 'An internship or research project with a professor'),
    Y('Year 4', 'Ship AI products', ['LLM apps and RAG', 'MLOps basics', 'Cloud (AWS, Azure or GCP)', 'Interview practice'], 'An end-to-end AI app with users', 'A portfolio that shows one problem solved well'),
  ]),
  R('data', 'Data science and analytics', 'Data Science', 'CSE, ISE, AI & ML, any branch', ['Data analyst', 'Business analyst', 'Junior data scientist'], [
    Y('Year 1', 'Foundations', ['Excel', 'Python', 'Statistics', 'SQL basics'], 'A dashboard from a public dataset', 'Confident with spreadsheets and SQL queries'),
    Y('Year 2', 'Analysis', ['pandas', 'Data visualisation', 'Advanced SQL', 'Power BI or Tableau'], 'An analysis report that answers one business question', 'Three portfolio projects'),
    Y('Year 3', 'Modelling', ['Machine learning basics', 'A/B testing', 'Data cleaning at scale', 'Storytelling with data'], 'A model that predicts something useful, with a write-up', 'A data internship'),
    Y('Year 4', 'Get hired', ['Case interviews', 'SQL interview practice', 'Cloud data tools', 'Domain knowledge'], 'A case study for a real company', 'Applications to analyst roles'),
  ]),
  R('security', 'Cybersecurity', 'Cybersecurity', 'CSE, ISE, ECE', ['Security analyst (SOC)', 'Application security trainee', 'Network security engineer'], [
    Y('Year 1', 'How computers talk', ['Linux', 'Networking basics (TCP/IP)', 'Python scripting', 'How the web works'], 'Set up a home lab with virtual machines', 'Comfortable on the command line'),
    Y('Year 2', 'Security basics', ['Cryptography basics', 'Web vulnerabilities (OWASP Top 10)', 'Wireshark', 'Operating systems'], 'Solve beginner capture-the-flag challenges', 'A write-up blog of what you solved'),
    Y('Year 3', 'Specialise', ['Penetration testing', 'SIEM and log analysis', 'Cloud security basics', 'Secure coding'], 'Find and report a bug in an open-source app', 'A security internship or bug bounty'),
    Y('Year 4', 'Get hired', ['Incident response', 'A certification such as CompTIA Security+', 'Interview practice', 'Threat modelling'], 'A documented security assessment', 'Applications to SOC and security roles'),
  ]),
  R('cloud', 'Cloud and DevOps', 'Cloud and DevOps', 'CSE, ISE', ['Cloud support engineer', 'DevOps engineer (graduate)', 'Site reliability trainee'], [
    Y('Year 1', 'Foundations', ['Linux', 'Python or Bash', 'Networking basics', 'Git'], 'Host a static website', 'Comfortable on Linux servers'),
    Y('Year 2', 'Systems', ['Databases', 'Web servers', 'Docker', 'Operating systems'], 'Containerise a web app with Docker', 'Can run an app end to end'),
    Y('Year 3', 'Cloud', ['AWS, Azure or GCP', 'CI/CD pipelines', 'Kubernetes basics', 'Infrastructure as code'], 'Deploy an app with automatic builds and tests', 'A cloud certification (associate level)'),
    Y('Year 4', 'Production skills', ['Monitoring and logging', 'Security basics', 'Cost control', 'Interview practice'], 'Run a project with monitoring and alerts', 'Applications to cloud and DevOps roles'),
  ]),
  R('vlsi', 'VLSI and semiconductors', 'VLSI', 'ECE, EEE', ['Design verification engineer', 'Physical design engineer', 'Analog layout engineer'], [
    Y('Year 1', 'Electronics basics', ['Circuit theory', 'C programming', 'Digital logic', 'Basic electronics lab'], 'Build simple logic circuits on a breadboard', 'Strong basics in circuits'),
    Y('Year 2', 'Digital design', ['Verilog', 'Digital electronics', 'Microprocessors', 'Signals and systems'], 'A small processor or counter in Verilog', 'Can write and simulate Verilog'),
    Y('Year 3', 'Choose a track', ['SystemVerilog and UVM (verification)', 'CMOS and static timing (physical design)', 'Scripting (Python, Tcl, Perl)', 'FPGA'], 'A verified design on an FPGA board', 'An internship at a semiconductor company'),
    Y('Year 4', 'Get hired', ['Interview practice: digital design', 'Industry EDA tools', 'Low-power design', 'Your track in depth'], 'A project in your chosen track with reports', 'Applications to VLSI roles'),
  ]),
  R('embedded', 'Embedded systems and IoT', 'Embedded Systems', 'ECE, EEE, CSE', ['Embedded software engineer', 'Firmware engineer', 'IoT developer'], [
    Y('Year 1', 'Foundations', ['C programming', 'Basic electronics', 'Digital logic', 'Arduino'], 'An Arduino project with sensors', 'Comfortable with C and a breadboard'),
    Y('Year 2', 'Microcontrollers', ['ARM microcontrollers', 'Embedded C', 'Communication protocols (UART, I2C, SPI)', 'Data structures'], 'A sensor device that logs data', 'Can read a datasheet'),
    Y('Year 3', 'Real systems', ['RTOS', 'Embedded Linux', 'PCB design basics', 'IoT cloud platforms'], 'A connected device with a phone or web dashboard', 'An internship in embedded or automotive'),
    Y('Year 4', 'Get hired', ['Debugging tools', 'Automotive basics (CAN, AUTOSAR)', 'Testing', 'Interview practice'], 'A complete product prototype', 'Applications to embedded roles'),
  ]),
  R('ev', 'Electric vehicles', 'Electric Vehicles', 'EEE, ME, ECE, Automobile', ['Battery engineer (graduate)', 'Powertrain engineer', 'Embedded engineer (automotive)'], [
    Y('Year 1', 'Foundations', ['Physics and maths', 'Basic electrical circuits', 'MATLAB or Python', 'Engineering drawing'], 'A small motor control experiment', 'Strong basics in electrical circuits'),
    Y('Year 2', 'Core subjects', ['Electrical machines', 'Power electronics', 'Thermodynamics', 'Microcontrollers'], 'A DC motor speed controller', 'Can simulate a circuit in MATLAB/Simulink'),
    Y('Year 3', 'EV systems', ['Battery management systems', 'Motor drives', 'Vehicle dynamics', 'CAN communication'], 'A battery pack monitor or EV student team project', 'An internship at an EV or auto company'),
    Y('Year 4', 'Get hired', ['Charging systems', 'Safety standards', 'Simulation tools', 'Interview practice'], 'A documented EV subsystem project', 'Applications to EV roles'),
  ]),
  R('robotics', 'Robotics and automation', 'Robotics', 'Robotics, ME, ECE, EEE', ['Automation engineer', 'Robotics engineer (graduate)', 'PLC programmer'], [
    Y('Year 1', 'Foundations', ['Maths and mechanics', 'Python or C++', 'Basic electronics', 'CAD basics'], 'A line-following robot', 'Comfortable with sensors and motors'),
    Y('Year 2', 'Core subjects', ['Kinematics', 'Control systems', 'Microcontrollers', 'Linux'], 'A robot arm that picks up objects', 'Can tune a PID controller'),
    Y('Year 3', 'Robots that think', ['ROS', 'Computer vision', 'PLC and industrial automation', 'Path planning'], 'A robot that navigates on its own', 'An internship or robotics competition'),
    Y('Year 4', 'Get hired', ['SLAM and sensor fusion', 'Industrial robots', 'Simulation (Gazebo)', 'Interview practice'], 'A complete robot project with video', 'Applications to automation roles'),
  ]),
  R('mechanical', 'Mechanical design and manufacturing', 'Mechanical Engineering', 'ME, Industrial, Automobile', ['Graduate engineer trainee', 'Design engineer', 'Production engineer', 'Quality engineer'], [
    Y('Year 1', 'Foundations', ['Engineering drawing', 'Mechanics', 'Workshop practice', 'AutoCAD'], 'Draw and 3D-print a simple part', 'Can read engineering drawings'),
    Y('Year 2', 'Core subjects', ['Strength of materials', 'Thermodynamics', 'SolidWorks or CATIA', 'Manufacturing processes'], 'Design an assembly in CAD', 'Confident in one CAD tool'),
    Y('Year 3', 'Specialise', ['FEA (ANSYS)', 'GD&T', 'CNC and CAM', 'Lean manufacturing'], 'An analysed and built prototype (SAE team counts)', 'A plant or design internship'),
    Y('Year 4', 'Get hired', ['Quality tools (Six Sigma basics)', 'Industry 4.0 basics', 'Python for engineers', 'Interview practice'], 'A final-year project with an industry problem', 'Applications to core and GET roles'),
  ]),
  R('civil', 'Civil and infrastructure', 'Civil Engineering', 'Civil', ['Site engineer', 'Structural design engineer (graduate)', 'Quantity surveyor', 'Planning engineer'], [
    Y('Year 1', 'Foundations', ['Engineering drawing', 'Mechanics', 'Surveying basics', 'AutoCAD'], 'Draw a house plan in AutoCAD', 'Can read building drawings'),
    Y('Year 2', 'Core subjects', ['Structural analysis', 'Building materials', 'Fluid mechanics', 'Revit'], 'A 3D model of a building in Revit', 'Confident in AutoCAD and Revit'),
    Y('Year 3', 'Specialise', ['STAAD.Pro or ETABS', 'Concrete and steel design', 'Estimation and costing', 'Geotechnical basics'], 'Design a small structure with calculations', 'A site internship'),
    Y('Year 4', 'Get hired', ['Project management (Primavera or MS Project)', 'Codes (IS 456, IS 800)', 'BIM', 'Interview practice'], 'A final-year project with site data', 'Applications to construction and design firms'),
  ]),
  R('electrical', 'Electrical and power', 'Electrical Engineering', 'EEE', ['Graduate engineer trainee', 'Electrical design engineer', 'Power systems engineer'], [
    Y('Year 1', 'Foundations', ['Circuit theory', 'Maths', 'Basic electronics', 'MATLAB'], 'Wire and test a small circuit', 'Strong basics in circuits'),
    Y('Year 2', 'Core subjects', ['Electrical machines', 'Power electronics', 'Control systems', 'Microcontrollers'], 'An inverter or converter on a test board', 'Can simulate in MATLAB/Simulink'),
    Y('Year 3', 'Specialise', ['Power systems', 'Protection and switchgear', 'Renewable energy', 'PLC and SCADA'], 'A solar or protection project', 'An internship at a utility or manufacturer'),
    Y('Year 4', 'Get hired', ['Electrical design tools (ETAP, AutoCAD Electrical)', 'Standards and safety', 'PSU exam preparation (GATE)', 'Interview practice'], 'A final-year project with measurements', 'Applications to core and PSU roles'),
  ]),
]
