import { useEffect, useState } from "react";
import { dateLabel, type Page } from "../exams/examApi";
import { message, request } from "../questions/questionApi";
import { evaluationUrl } from "./evaluationApi";

type LiveAttempt = { id: string; candidate: string; exam: string; deadline: string; events: number; counted: number };

export default function LiveIntegrity() {
  const [data, setData] = useState<Page<LiveAttempt> | null>(null);
  const [error, setError] = useState("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function load() {
      try {
        const result = await request<Page<LiveAttempt>>(`${evaluationUrl}live/?page=${page}`, {
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setData(result);
        setError("");
      } catch (failure) {
        if (controller.signal.aborted) return;
        setError(message(failure));
        if (page > 1) setPage(1);
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5000);
    }
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [page]);

  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">Loading active attempts…</p>;
  if (!data.results.length) return <p>No active attempts with live monitoring enabled.</p>;
  return <>
    <div className="table-wrap"><table>
      <thead><tr><th>Candidate</th><th>Exam</th><th>Deadline</th><th>Focus events</th><th>Counted switches</th></tr></thead>
      <tbody>{data.results.map(attempt => <tr key={attempt.id}>
        <td>{attempt.candidate}</td><td>{attempt.exam}</td><td>{dateLabel(attempt.deadline)}</td>
        <td>{attempt.events}</td><td>{attempt.counted}</td>
      </tr>)}</tbody>
    </table></div>
    <div className="question-actions">
      <button type="button" className="secondary-button" disabled={!data.previous}
        onClick={() => setPage(value => value - 1)}>Previous</button>
      <button type="button" className="secondary-button" disabled={!data.next}
        onClick={() => setPage(value => value + 1)}>Next</button>
    </div>
  </>;
}
