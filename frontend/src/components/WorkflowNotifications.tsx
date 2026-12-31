import { useEffect, useState, useRef } from "react";
import { Link } from "react-router-dom";
import { Bell } from "lucide-react";
import { workflow, type Job } from "../lib/workflows";

export default function WorkflowNotifications() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState(false);
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">(
    () => typeof Notification === "undefined" ? "unsupported" : Notification.permission
  );
  const notified = useRef(new Set<string>());
  useEffect(() => {
    let active = true;
    const refresh = async () => {
      try {
        const data = await workflow<Job[]>("/generation");
        if (active) {
          setJobs(data);
          setError(false);
          for (const job of data) {
            if (!job.read && (job.status === "completed" || job.status === "failed") && !notified.current.has(job.id)) {
              notified.current.add(job.id);
              if (typeof Notification !== "undefined" && Notification.permission === "granted") {
                try { new Notification("IndianMatter · " + job.status, { body: job.formula }); } catch { /* In-app activity remains available. */ }
              }
            }
          }
        }
      } catch { if (active) setError(true); }
    };
    void refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);
  const unread = jobs.filter(j => !j.read && (j.status === "completed" || j.status === "failed")).length;
  return <div className="relative">
    <button type="button" aria-label="Notifications" aria-expanded={open} onClick={() => setOpen(!open)}
      className="relative w-9 h-9 rounded-full grid place-items-center hover:bg-slate-100">
      <Bell size={18} />
      {unread > 0 && <span className="absolute -top-1 -right-1 bg-red-600 text-white rounded-full text-[10px] px-1">{unread}</span>}
    </button>
    {open && <section className="absolute right-0 top-11 w-72 max-w-[85vw] max-h-[65vh] overflow-auto bg-white border rounded-xl shadow-xl p-3 z-50">
      <h2 className="font-bold mb-2">Model activity</h2>
      {permission === "default" && <button type="button" className="text-sm text-orange-700 underline mb-2"
        onClick={() => { void Notification.requestPermission().then(setPermission); }}>Enable desktop notifications</button>}
      {permission === "denied" && <p className="text-xs mb-2">Desktop notifications are blocked in browser settings.</p>}
      {error && <p role="alert" className="text-sm text-red-700">Activity is temporarily unavailable.</p>}
      {!error && !jobs.length && <p className="text-sm">No generation jobs yet.</p>}
      {jobs.map(j => <Link key={j.id} onClick={() => {
        setOpen(false);
        if (j.status === "completed" || j.status === "failed") {
          void workflow("/generation/" + encodeURIComponent(j.id) + "/read", {}).catch(() => {});
          setJobs(items => items.map(item => item.id === j.id ? { ...item, read: true } : item));
        }
      }} to={(j.kind === "prediction" ? "/app/predict?job=" : "/app/cif-gen?job=") + encodeURIComponent(j.id)}
        className="block p-2 rounded-lg hover:bg-slate-100 text-sm break-words">
        <strong>{j.formula}</strong> · {j.status} {!j.read && "• New"}
      </Link>)}
    </section>}
  </div>;
}
