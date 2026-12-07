const modules = [
  {
    number: '01',
    title: 'Suspicious media screening',
    description: 'Check basic image, audio, and document signals, then send uncertain files for human review.',
    route: '/screening',
  },
  {
    number: '02',
    title: 'Privacy audit',
    description: 'Scan a synthetic CSV for possible personal-data exposure without displaying matched values.',
    route: '/privacy',
  },
  {
    number: '03',
    title: 'Agent action review',
    description: 'Prepare a draft, approve or reject it, and revert approval. Nothing is sent to external systems.',
    route: '/agent',
  },
  {
    number: '04',
    title: 'Document assistant',
    description: 'Search a text-based policy PDF for a supporting quote and its page reference.',
    route: '/documents',
  },
  {
    number: '05',
    title: 'Luganda message triage',
    description: 'Classify a Luganda-English text sample and save a human correction for review.',
    route: '/language',
  },
  {
    number: '06',
    title: 'AI evaluation',
    description: 'Compare clearly labelled synthetic accuracy, hallucination, latency, and cost examples.',
    route: '/evaluation',
  },
]

const platformConnected = Boolean(process.env.TRUST_PLATFORM_URL)

export default function Page() {
  return (
    <main className="trust-home">
      <header className="trust-header">
        <a className="trust-brand" href="/" aria-label="Kawa Trust home">
          <span className="trust-mark">K</span>
          <span>
            Kawa <span className="trust-brand-muted">/ trust</span>
            <small>UGANDA DIGITAL TRUST WORKSPACE</small>
          </span>
        </a>
        <span className={`connection-status ${platformConnected ? 'is-connected' : ''}`}>
          <span aria-hidden="true" />
          {platformConnected ? 'WORKSPACE CONNECTED' : 'DEMO WORKSPACE'}
        </span>
      </header>

      <section className="trust-hero">
        <div className="trust-eyebrow">DIGITAL TRUST, WITH PEOPLE IN CONTROL</div>
        <h1>Better signals.<br />Better decisions.</h1>
        <p>
          One workspace to review digital risk, protect sensitive information, and keep AI-assisted
          decisions accountable.
        </p>
        {platformConnected ? (
          <a className="trust-button" href="/login">Open the workspace <span aria-hidden="true">→</span></a>
        ) : (
          <div className="connection-notice" role="status">
            <strong>The demo workspace is not connected yet.</strong>
            <span>
              Connect the Flask app with the <code>TRUST_PLATFORM_URL</code> deployment setting to
              enable sign-in and module tools on this site.
            </span>
          </div>
        )}
        <div className="trust-assurance">
          <span className="assurance-icon" aria-hidden="true">i</span>
          <span><strong>Risk assessment, not proof.</strong> Every result needs human review.</span>
        </div>
      </section>

      <section className="trust-modules" aria-labelledby="modules-title">
        <div className="trust-section-heading">
          <div>
            <div className="trust-eyebrow">ONE WORKSPACE · SIX TOOLS</div>
            <h2 id="modules-title">What can your team do?</h2>
          </div>
          <p>Use synthetic examples to explore each workflow. Do not upload customer data.</p>
        </div>
        <div className="trust-module-grid">
          {modules.map((module) => (
            <article className="trust-module-card" key={module.number}>
              <span className="trust-module-number">{module.number}</span>
              <h3>{module.title}</h3>
              <p>{module.description}</p>
              {platformConnected ? (
                <a href={module.route}>Open module <span aria-hidden="true">↗</span></a>
              ) : (
                <span className="module-disabled">Available when workspace is connected</span>
              )}
            </article>
          ))}
        </div>
      </section>

      <section className="trust-steps" aria-labelledby="steps-title">
        <div>
          <div className="trust-eyebrow">A SIMPLE REVIEW WORKFLOW</div>
          <h2 id="steps-title">How a user gets started</h2>
        </div>
        <ol>
          <li><span>1</span><div><strong>Sign in</strong><p>Open the demo workspace with the credentials provided for your installation.</p></div></li>
          <li><span>2</span><div><strong>Choose a module</strong><p>Upload a synthetic sample or enter a fictional message, depending on the workflow.</p></div></li>
          <li><span>3</span><div><strong>Review the result</strong><p>Check the supporting signals, correct mistakes, and make the final decision yourself.</p></div></li>
        </ol>
      </section>

      <footer className="trust-footer">
        <span>KAWA TRUST <span aria-hidden="true">·</span> UGANDA</span>
        <p>This demonstration is not a production verification service. Use synthetic data only.</p>
        <strong>This is a risk assessment tool, not definitive proof. Human review required.</strong>
      </footer>
    </main>
  )
}
