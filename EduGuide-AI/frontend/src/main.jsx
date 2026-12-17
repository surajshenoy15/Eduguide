import React,{Suspense,lazy} from 'react'
import {createRoot} from 'react-dom/client'
import {BrowserRouter,Routes,Route,Navigate} from 'react-router-dom'
import {AuthProvider,AppToast,useAuth} from './components/UI'
import LoadingScreen from './components/LoadingScreen'
import {BrandLoader,CursorFollower,RouteTransition,Splash,TopProgress,useInteractions} from './components/Motion'
import Home,{CollegeLanding} from './pages/Home'
import CareerIntelligence from './pages/CareerIntelligence'
import Predict from './pages/Predict'
import Unlock,{PaymentReturn} from './features/start/Unlock'
import ReportWorkspace from './features/report/ReportWorkspace'
import {MyPredictions} from './pages/Reports'
import Guide from './pages/Guide'
import LegalPage from './pages/LegalPage'
import ReportChat from './pages/ReportChat'
const CopyCode = React.lazy(() => import('./pages/CopyCode'))
import ChatWidget from './components/ChatWidget'
import './styles/main.css'
import './styles/professional-v2.css'
import './styles/theme-v3.css'
import './styles/design-system.css'
import './styles/admin-console.css'
import './styles/theme.css'
import './styles/nav.css'
// Students never download the console.
const StaffSetup=lazy(()=>import('./features/admin/StaffSetup'))
const UIKit=lazy(()=>import('./pages/UIKit'))
const Admin=lazy(()=>import('./pages/Admin'))
const AdminLogin=lazy(()=>import('./pages/Admin').then(m=>({default:m.AdminLogin})))
function Shell({children}){const {loading}=useAuth();useInteractions();return <><Splash ready={!loading}/><TopProgress/><CursorFollower/>{children}</>}
function App(){return <BrowserRouter><AuthProvider><Shell><AppToast/><RouteTransition><Suspense fallback={<LoadingScreen title="Loading" overlay={false}/>}><Routes><Route path="/" element={<Home/>}/>
<Route path="/college-intelligence" element={<CollegeLanding/>}/>
<Route path="/career-intelligence" element={<CareerIntelligence/>}/><Route path="/predict" element={<Predict/>}/><Route path="/guide" element={<Guide/>}/><Route path="/legal/:kind" element={<LegalPage/>}/><Route path="/unlock" element={<Unlock/>}/><Route path="/code" element={<CopyCode/>}/><Route path="/checkout/:id" element={<Unlock/>}/><Route path="/payment-return" element={<PaymentReturn/>}/><Route path="/report/:id" element={<ReportWorkspace/>}/><Route path="/predictions/:id/chat" element={<ReportChat/>}/><Route path="/my-predictions" element={<MyPredictions/>}/><Route path="/admin/login" element={<AdminLogin/>}/><Route path="/admin/setup" element={<StaffSetup/>}/><Route path="/admin" element={<Admin/>}/><Route path="/ui-kit" element={<UIKit/>}/><Route path="*" element={<Navigate to="/" replace/>}/></Routes></Suspense></RouteTransition><ChatWidget/></Shell></AuthProvider></BrowserRouter>}
createRoot(document.getElementById('root')).render(<App/>)
