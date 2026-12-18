import { dailyBrief } from '../utils/dailyBrief'

export default function DailyBrief({ items, loading, incomplete, onOpen }) {
  const brief = dailyBrief(items)
  return <section className="daily-brief" aria-labelledby="daily-brief-title">
    <div><h2 id="daily-brief-title">Daily brief</h2>
      <p role="status">{loading ? 'Checking saved deadlines…' : incomplete ? 'Task refresh is incomplete. Available items remain below; retry the refresh for current counts.' : brief.overdue + brief.dueToday + brief.upcoming
        ? `${brief.overdue} overdue · ${brief.dueToday} due today · ${brief.upcoming} due in the next 7 days.`
        : 'No dated tasks need attention in the next 7 days.'}</p>
      <small>Saved task deadlines · {brief.timezone}. No AI ranking.</small>
    </div><button className="button secondary" type="button" onClick={onOpen}>Open tasks</button>
  </section>
}
