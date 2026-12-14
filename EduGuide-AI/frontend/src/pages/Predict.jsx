import React from 'react'
import {Link} from 'react-router-dom'
import {Footer, Header} from '../components/UI'
import StartForm from '../features/start/StartForm'
import './home.css'

export default function Predict() {
  return <><Header/><main className="start-page" id="main">
    <h1>Find your colleges.</h1>
    <p>A few quick answers from your rank card. Not sure about a branch? <Link to="/career-intelligence">See where each one leads</Link>, free.</p>
    <StartForm/>
  </main><Footer/></>
}
