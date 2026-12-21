export function PrivacyPolicy() {
  return <>
    <p className="public-note">Last updated: <time dateTime="2026-12-21">December 21, 2026</time></p>
    <p>This Privacy Policy describes how Dehaze collects, accesses, uses, stores and discloses information in connection with its productivity application, website and associated services. It applies to account authentication, workspace records, AI features, notifications and the optional Google Calendar integration.</p>

    <h2>1. Information processed by the service</h2>
    <p><strong>Account and authentication information.</strong> Supabase Auth processes the email address and credentials used to register and sign in, authentication messages and session information. Dehaze associates workspace records with the authenticated account identifier. Dehaze does not collect your Google password.</p>
    <p><strong>Workspace content.</strong> The service processes tasks, notes, original captures, descriptions, priorities, deadlines, timezones, recurrence rules, routine history, reminders, notification states, preferences and related timestamps. It also processes conversation messages, attached context, extracted screenshot text, proposed actions, approvals, execution results and recovery records.</p>
    <p><strong>Images.</strong> Screenshot Import processes the image and context you submit. The backend validates and re-encodes the image in memory before sending it to OpenAI. It does not save an uploaded image file. Extracted text, edited drafts and records you save can persist separately from the original image.</p>
    <p><strong>Technical information.</strong> Hosting and authentication services process connection information, including IP addresses, request timestamps and browser information needed to deliver and secure the service. Application diagnostics include operation states, error categories, request timing and AI usage measurements such as token counts. These diagnostics are distinct from the messages and action histories stored as application records.</p>

    <h2>2. Purposes of processing</h2>
    <p>Dehaze uses this information to authenticate users; provide private workspaces; organize tasks and routines; process conversations and screenshots; prepare briefings; execute requested and authorized actions; deliver enabled reminders; preserve history and recovery information; prevent duplicate operations; and maintain the security and operation of the service. The application does not provide advertising or advertising-targeting features.</p>

    <h2>3. AI processing and OpenAI</h2>
    <p>When you use AI Chat, AI-assisted Quick Capture or Screenshot Import, Dehaze sends relevant content to the OpenAI API. This can include your message, conversation history, context you attach, records retrieved for the request, tool results, action outcomes and submitted screenshot content. Removing a context marker detaches that reference; it does not prevent the assistant from retrieving other records that your account is authorized to access.</p>
    <p>AI assistance for Daily Brief is disabled by default. Enabling it in Settings and saving the preference authorizes AI-assisted brief generation. The brief uses a bounded selection of task titles, dates, priorities and routine information; Calendar inclusion is a separate choice. When AI assistance is disabled, the backend returns a deterministic briefing without requesting model generation, including when you refresh or change Calendar inclusion. Requests already in progress can finish.</p>
    <p>Dehaze submits AI requests with response storage disabled through the API's <code>store=False</code> option. This is not a zero-retention guarantee: OpenAI's abuse-monitoring retention and other applicable API data controls remain separate from Dehaze's own conversation storage. OpenAI's data handling is described in its <a href="https://developers.openai.com/api/docs/guides/your-data">API data controls</a>.</p>

    <h2>4. Google Calendar permissions and data access</h2>
    <p>Connecting Google Calendar is optional and separate from signing in to Dehaze. Google authorization grants these scopes:</p>
    <ul>
      <li><code>https://www.googleapis.com/auth/calendar.events</code>: read events and perform event creation, editing and deletion on calendars for which your Google account has the required permissions.</li>
      <li><code>https://www.googleapis.com/auth/calendar.calendarlist.readonly</code>: list accessible calendars and read calendar names, identifiers, timezones, access roles and related calendar settings.</li>
    </ul>
    <p>For Calendar features, Dehaze accesses relevant event identifiers, titles, descriptions, locations, start and end values, all-day status, recurrence and event status, your response status, organizer eligibility, reminder settings, event links and version or recovery metadata. These permissions do not provide Gmail or Google Drive access, or permission to administer calendar sharing or create calendars.</p>
    <p>Calendar data supports the agenda and Calendar views, selection of a destination calendar, scheduling and conflict review, requested event operations, supported Undo and recovery, and enabled Calendar reminders. Background reminder processing can read event details and refresh authorization credentials without an open browser. It does not use AI to dispatch reminders.</p>
    <p>A manual Calendar submission authorizes its requested operation. AI-originated Calendar writes require explicit approval of the proposed actions. Connecting Google does not itself approve an AI event creation, edit or deletion. Events written to a shared calendar remain subject to Google's sharing settings and the permissions of that calendar.</p>

    <h2>5. Google data used with AI and Limited Use</h2>
    <p>When you request Calendar assistance through AI Chat or Quick Capture, relevant Calendar results can be included in the content sent to OpenAI for that request and subsequent conversation context. If both AI-assisted Daily Brief and Calendar inclusion are enabled, a limited set of Calendar titles, dates and scheduling facts can be sent to OpenAI to prepare the brief. Calendar inclusion alone does not enable AI generation.</p>
    <p>Google-derived content can also be retained in the conversation, an action proposal or receipt, a Calendar operation result, a reminder record or a cached brief. This retention supports the visible history, execution, duplicate prevention and recovery features; Dehaze does not maintain a full synchronized copy of your Google Calendar.</p>
    <p>Dehaze's use and transfer of information received from Google APIs adheres to the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>, including its Limited Use requirements, and the <a href="https://developers.google.com/workspace/workspace-api-user-data-developer-policy">Google Workspace user data and developer policy</a>.</p>
    <p>Google API data is not sold, supplied to advertising platforms or data brokers, used for personalized advertising, used for credit or lending decisions, or used to develop, train or improve generalized AI or machine-learning models. Transfers to OpenAI are for the disclosed, user-facing inference features, not generalized model training.</p>
    <p>Access to Google data by people is restricted to circumstances permitted by Google's policies: your affirmative agreement to review specific data, security investigation, compliance with applicable law, or aggregated internal operations permitted by those policies. Other transfers are limited to the disclosed user-facing features with your consent, security needs, legal obligations, or a permitted transfer of the service with your prior explicit consent.</p>

    <h2>6. Service providers and disclosures</h2>
    <p>Dehaze uses Supabase for authentication and PostgreSQL storage, Vercel for frontend hosting, Railway for the backend and background worker, OpenAI for the AI processing described above, and Google for connected Calendar operations. Authentication emails are handled through Supabase Auth and its email-delivery providers. These providers process information necessary for their respective functions and under their applicable service agreements and policies.</p>
    <p>Provider information is available from <a href="https://supabase.com/privacy">Supabase</a>, <a href="https://vercel.com/legal/privacy-notice">Vercel</a>, <a href="https://railway.com/legal/privacy">Railway</a>, <a href="https://developers.openai.com/api/docs/guides/your-data">OpenAI</a> and <a href="https://policies.google.com/privacy">Google</a>. Processing and storage can occur outside your country through these services. Dehaze does not promise storage in a particular jurisdiction.</p>
    <p>Information can be disclosed when required by applicable law or necessary to investigate abuse or protect the service and its users. Google API data remains subject to the Limited Use restrictions stated above.</p>

    <h2>7. Storage, retention and deletion</h2>
    <p>Workspace records and permanent conversations remain stored until removed through supported controls. Archiving a record or dismissing a notification does not permanently delete it. Deleting a task or other current record does not erase prior messages, action snapshots, receipts or recovery records that refer to it. Cached brief content remains until replaced; disabling AI assistance stops new generation but does not erase an existing stored cache.</p>
    <p>Temporary Quick Capture conversations expire after 24 hours of meaningful inactivity. Expiration prevents further interaction; it is not a promise of physical deletion at exactly 24 hours. Cleanup runs in bounded batches and defers deletion while processing, external-operation recovery or Undo is active. Protected historical conversations are not automatically swept. Saved tasks, notes, routines, reminders and Google events survive temporary-conversation expiration or clearing. Lightweight tombstones remain to prevent stale requests from recreating deleted history.</p>
    <p>Deleting a conversation removes its conversation history and associated action records under the service's deletion behavior, without deleting independent workspace resources or Google events created from it. Other independent Calendar operation, notification and cache records have separate lifecycles. The interface does not provide whole-account deletion or data export.</p>
    <p>Operational logs and backup copies are separate from active application records and are subject to provider retention schedules and legal preservation requirements. The Quick Capture expiration period does not apply to provider logs or backups, and deletion from the application does not immediately erase those copies.</p>

    <h2>8. Disconnecting Google and revoking access</h2>
    <p>Use Disconnect in Calendar or Settings to clear credentials and pending authorization state from the active Dehaze connection and reset its selected calendar. You can separately revoke Dehaze's access in your <a href="https://myaccount.google.com/connections">Google account connections</a>. Revocation and disconnect are distinct controls. An operation already sent to Google can still complete.</p>
    <p>Disconnecting does not delete events in Google Calendar or previously saved conversation content, receipts, operation results, reminder history or brief snapshots. Manage Google events through the available Calendar controls or Google Calendar itself, and delete Dehaze conversation or workspace records through their supported controls.</p>

    <h2>9. Browser storage and notifications</h2>
    <p>The browser stores authentication sessions, preferences, drafts, temporary-conversation references, screenshot-review drafts and pending-operation identifiers to restore sessions and recover interrupted work. User-dependent state is associated with the active account. Appearance preferences can remain on the device after sign-out; clearing browser site data removes local storage but does not delete server records or revoke Google's authorization.</p>
    <p>Browser notification permission is optional. Browser alerts require permission and an open Dehaze tab; persistent in-app notifications do not require that permission. Dehaze does not provide Web Push or email reminder delivery. Notification text can be visible through your operating system or browser to someone using the same device.</p>

    <h2>10. Security and user choices</h2>
    <p>The hosted service uses authenticated access, owner-scoped database controls and encrypted server-side storage of Google authorization credentials. Those credentials are not returned to the frontend or sent to OpenAI. Dehaze is not end-to-end encrypted: the application and its service providers process content needed to operate the features. No method of storage or transmission eliminates all security risks.</p>
    <p>You can use direct task and routine controls without connecting Google, disable AI-assisted Daily Brief, exclude Calendar from the brief, decline browser notification permission, disconnect Google, and remove supported records. General AI Chat and Screenshot Import still send their request content to OpenAI when you choose to use them; disabling AI-assisted Daily Brief does not disable those separate features. Applicable statutory privacy rights are not limited by this Policy.</p>

    <h2>11. Children and policy changes</h2>
    <p>Dehaze is not directed to children under 13. Children under 13 must not create an account or submit personal information through the service.</p>
    <p>Changes to this Policy are published on this page with an updated revision date. A new use or transfer of Google data outside the purposes previously disclosed requires notice and any additional consent required by Google's policies and applicable law before that new processing begins.</p>
  </>
}

export function TermsOfService() {
  return <>
    <p className="public-note">Last updated: <time dateTime="2026-12-21">December 21, 2026</time></p>
    <p>These Terms of Service govern access to and use of Dehaze, including its website, productivity workspace, AI features and integrations (the “Service”). By accessing or using the Service, you agree to these Terms. If you do not agree, do not use the Service. Information handling is described in the <a href="/privacy">Privacy Policy</a>.</p>

    <h2>1. Eligibility and account responsibility</h2>
    <p>You must have the legal capacity to accept these Terms. If parental or guardian permission is required by applicable law, obtain it before using the Service. Dehaze is not intended for children under 13.</p>
    <p>You are responsible for providing accurate account information, protecting your credentials, maintaining access to your email account, and the activities you authorize through your account. Do not share access tokens or Google authorization credentials, impersonate another person, or access another user's workspace without authorization.</p>

    <h2>2. Permitted use</h2>
    <p>Dehaze provides task and note organization, routines, reminders, conversations, screenshot interpretation and optional Calendar assistance. Subject to these Terms, you may use the available interfaces for lawful productivity purposes.</p>
    <p>You must not use the Service to infringe another person's rights, submit content you have no authority to process, distribute malicious software, harass or exploit others, interfere with service operation, evade usage limits, extract credentials, bypass ownership or approval controls, or obtain unauthorized access to systems or data. Security research does not authorize access to other users' information or disruption of the Service.</p>

    <h2>3. Your content and processing authorization</h2>
    <p>You retain the rights you hold in content you submit. You authorize Dehaze and the service providers identified in the Privacy Policy to host, copy, process, transmit and display that content only as necessary to provide the features you use, preserve supported history and recovery records, secure the Service, and comply with applicable law. This authorization does not transfer ownership of your content or authorize generalized AI-model training with Google API data.</p>
    <p>You are responsible for obtaining the permissions necessary to submit screenshots, event descriptions and other information relating to third parties. Do not submit passwords, access credentials or information that you are not authorized to disclose to the providers used by the requested feature.</p>

    <h2>4. AI output, approval and direct actions</h2>
    <p>AI output is generated automatically and can contain mistakes or omissions. Verify titles, identities, deadlines, dates, local times, timezones, recurrence, locations and destination calendars before relying on or approving an action. AI output is not professional advice and does not replace your judgment.</p>
    <p>AI-originated Google Calendar creation, editing and deletion require explicit approval. A batch approval authorizes the selected, validated actions shown for review. A manual Calendar form submission authorizes that direct operation. Google authorization alone is not approval of a particular AI write.</p>
    <p>Some reversible local actions requested through the assistant can save directly under the Service's action policy and offer Edit or Undo. Review their receipts. AI does not have permanent task-deletion authority; permanent deletion is a manual operation through supported controls. Undo is limited to supported operations and current record versions; it is not guaranteed to reverse every action or recreate deleted Google events.</p>
    <p>AI-assisted Daily Brief is optional and disabled by default. Saving an enabled preference permits generation for the applicable cache and explicit AI refreshes. Model requests can consume API resources. Turning the preference off prevents new Daily Brief generations but cannot cancel a request already in progress.</p>

    <h2>5. Google Calendar and other connected services</h2>
    <p>Connect only an account and calendars you are authorized to use. Your Google permissions determine which events the Service can access or change. Data written to shared calendars is visible according to Google's sharing rules. You remain responsible for the contents and destination of requested Calendar operations.</p>
    <p>Google, Supabase, OpenAI and hosting-provider availability, quotas, policies and authorization requirements can affect the Service. Your Google account remains subject to Google's applicable terms. Dehaze does not guarantee Google verification, continuing consent, provider availability or compatibility with every account configuration.</p>
    <p>After an uncertain response, use the recorded recovery or retry control rather than submitting the same intended mutation as a new action. Duplicate-prevention mechanisms reduce risk but do not provide an unconditional exactly-once guarantee across external failures.</p>

    <h2>6. Reminders and service availability</h2>
    <p>Dehaze is not an emergency, safety-critical or guaranteed deadline-notification service. Notification timing depends on the running worker, polling, network connectivity, authorization and provider availability. Browser alerts additionally require permission and an open application tab. Do not rely on Dehaze as the sole means of tracking examinations, appointments, medication or other time-sensitive obligations.</p>
    <p>The Service can be interrupted by maintenance, capacity limits, provider outages or security measures. No uninterrupted availability, fixed support response time or recovery deadline is promised.</p>

    <h2>7. Retention, deletion and ending use</h2>
    <p>Quick Capture is temporary. Expiration and clearing remove or retire conversation state under the Privacy Policy; independently saved resources remain. Permanent conversations and application histories have separate retention and deletion controls. Archive and dismissal are not permanent deletion.</p>
    <p>You can stop using Dehaze, sign out, disconnect Google, revoke Google's permission, and delete supported records. The interface does not provide whole-account deletion or data export. Disconnecting Dehaze does not delete your Google events or guarantee removal of previously stored history or provider backup copies.</p>
    <p>Access can be limited or suspended when reasonably necessary to address a violation of these Terms, unauthorized activity, a security risk, legal requirements or an interruption in supporting services. Suspension does not authorize additional use of Google data beyond the Privacy Policy and Google's applicable restrictions.</p>

    <h2>8. Intellectual property</h2>
    <p>The Service's software, design, branding and third-party materials remain subject to their respective owners' rights. Using Dehaze does not transfer those rights to you. Any separately applicable software license governs code distributed under that license. AI output is not warranted to be unique or eligible for intellectual-property protection.</p>

    <h2>9. Disclaimers and limitation of liability</h2>
    <p>To the extent permitted by applicable law, the Service is provided “as is” and “as available,” without warranties of merchantability, fitness for a particular purpose, non-infringement, accuracy or availability. You are responsible for reviewing actions and maintaining independent copies of information important to you.</p>
    <p>To the extent permitted by applicable law, the operators of Dehaze are not liable for indirect, incidental, special or consequential losses arising from use of the Service, including missed reminders, scheduling errors, lost opportunities or loss of data. These provisions do not exclude liability that cannot lawfully be excluded, including applicable statutory consumer protections or other non-waivable rights.</p>

    <h2>10. Changes and general provisions</h2>
    <p>Updates to these Terms are published here with a revised date and apply prospectively, subject to applicable law. Material changes to Google-data processing require the notices and consent described in the Privacy Policy. If you do not accept revised Terms, stop using the Service.</p>
    <p>If a provision is unenforceable, the remaining provisions continue to apply to the extent permitted by law. A failure to enforce a provision is not a waiver. These Terms do not impose mandatory arbitration or waive rights that applicable law makes non-waivable.</p>
  </>
}
