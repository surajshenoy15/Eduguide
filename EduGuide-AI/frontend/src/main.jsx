import React from 'react'
import {createRoot} from 'react-dom/client'
import {BrowserRouter,Routes,Route,Navigate} from 'react-router-dom'
import {AuthProvider,AppToast,useAuth} from './components/UI'
import {CursorFollower,RouteTransition,Splash,TopProgress,useInteractions} from './components/Motion'
import Home,{CollegeLanding} from './pages/Home'
import CareerIntelligence from './pages/CareerIntelligence'
import Predict from './pages/Predict'
import Checkout,{PaymentReturn} from './pages/Checkout'
import Report,{MyPredictions} from './pages/Reports'
import Admin,{AdminLogin} from './pages/Admin'
import UIKit from './pages/UIKit'
import Guide from './pages/Guide'
import LegalPage from './pages/LegalPage'
import ReportChat from './pages/ReportChat'
import ChatWidget from './components/ChatWidget'
import './styles/main.css'
import './styles/professional-v2.css'
import './styles/theme-v3.css'
import './styles/design-system.css'
import './styles/admin-console.css'
function Shell({children}){const {loading}=useAuth();useInteractions();return <><Splash ready={!loading}/><TopProgress/><CursorFollower/>{children}</>}
function App(){return <BrowserRouter><AuthProvider><Shell><AppToast/><RouteTransition><Routes><Route path="/" element={<Home/>}/>
<Route path="/college-intelligence" element={<CollegeLanding/>}/>
<Route path="/career-intelligence" element={<CareerIntelligence/>}/><Route path="/predict" element={<Predict/>}/><Route path="/guide" element={<Guide/>}/><Route path="/legal/:kind" element={<LegalPage/>}/><Route path="/checkout/:id" element={<Checkout/>}/><Route path="/payment-return" element={<PaymentReturn/>}/><Route path="/report/:id" element={<Report/>}/><Route path="/predictions/:id/chat" element={<ReportChat/>}/><Route path="/my-predictions" element={<MyPredictions/>}/><Route path="/admin/login" element={<AdminLogin/>}/><Route path="/admin" element={<Admin/>}/><Route path="/ui-kit" element={<UIKit/>}/><Route path="*" element={<Navigate to="/" replace/>}/></Routes></RouteTransition><ChatWidget/></Shell></AuthProvider></BrowserRouter>}
createRoot(document.getElementById('root')).render(<App/>)
