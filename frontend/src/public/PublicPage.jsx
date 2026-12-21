import './public.css'
import { PrivacyPolicy, TermsOfService } from './LegalPolicies'

const features = [
  ['A little space to think', 'Quick Capture is a temporary AI scratchpad for thoughts, questions and follow-ups. Save a task or note when you choose.'],
  ['A place for what matters', 'Keep tasks and notes in Focus, on the Horizon, or in your Thought Inbox. Track routines and their next occurrence.'],
  ['Help with the next step', 'Discuss plans in saved AI conversations, attach specific context, and review proposed changes before approving them.'],
]

export default function PublicPage({ page = 'home' }) {
  return <div className="public-page"><a className="public-skip" href="#public-main">Skip to content</a>
    <header className="public-header"><a className="public-brand" href="/home">Dehaze<span aria-hidden="true">◌</span></a><nav aria-label="Public navigation"><a href="/home#how-it-works">Explore Dehaze</a><a className="button secondary" href="/signin">Sign in</a><a className="button primary" href="/signup">Get started</a></nav></header>
    <main id="public-main" tabIndex={-1}>{page === 'home' ? <>
      <section className="public-hero"><div><p className="public-intro">A calmer place for your plans</p><h1>Clear your mind.<br />Find your focus.</h1><p className="public-description">Capture thoughts, organize tasks, and turn plans into action with an AI-assisted productivity workspace.</p><div className="public-actions"><a className="button primary" href="/signup">Get started with Dehaze <span aria-hidden="true">↗</span></a><a href="/signin">Already have an account? Sign in</a></div><p className="public-note">Room to think. Direct control over what gets saved.</p></div><div className="public-illustration" aria-hidden="true"><div className="paper paper-back" /><div className="paper paper-front"><span className="paper-label">A clearer day</span><div className="paper-line" /><div className="paper-line short" /><div className="paper-check">✓ <span>One thing at a time</span></div><div className="paper-line" /><div className="paper-line short" /></div><span className="public-orbit" /></div></section>
      <section id="how-it-works" className="public-features" aria-label="What you can do">{features.map(([title, text]) => <article key={title}><h2>{title}</h2><p>{text}</p></article>)}</section>
      <section className="public-calendar"><div><p className="public-intro">Your plans, in context</p><h2>Connect the Calendar you already use.</h2></div><div><p>Optionally connect Google Calendar to view events and plan around commitments. Choose your preferred calendar and review AI-proposed event changes before they are saved.</p><p>Dehaze requests access to your calendar list and events. Google authorization is separate from Dehaze sign-in. You can disconnect in Calendar.</p><a href="/privacy">How Calendar and AI data are used</a></div></section>
      <section className="public-closing"><h2>Start with what’s on your mind.</h2><a className="button primary" href="/signup">Create your account</a></section>
    </> : <article className="public-legal"><p className="public-intro">Dehaze</p><h1>{page === 'privacy' ? 'Privacy Policy' : 'Terms of Service'}</h1>{page === 'privacy' ? <PrivacyPolicy /> : <TermsOfService />}</article>}</main>
    <footer className="public-footer"><a className="public-brand" href="/home">Dehaze</a><p>A little clarity, one step at a time.</p><nav aria-label="Legal"><a href="/privacy">Privacy Policy</a><a href="/terms">Terms of Service</a><a href="/signin">Sign in</a></nav></footer>
  </div>
}
