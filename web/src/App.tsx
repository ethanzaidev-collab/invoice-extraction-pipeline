import { Archive, ChartNoAxesColumn, CheckCheck, CircleCheck, Inbox as InboxIcon, LogOut, ScrollText, Target } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { type Demo, type DemoUser, type Me, type Summary, get, send } from "./api";
import { Figures } from "./Figures";
import { type View, Inbox } from "./Inbox";
import { Log } from "./Log";
import { aside, initials, passed, waiting, working } from "./parts";
import { Results } from "./Results";
import { Review } from "./Review";

const readRoute = () => window.location.hash.replace(/^#\/?/, "");
const VIEWS: Record<string, View> = { "": "open", passed: "passed", aside: "aside" };

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [route, setRoute] = useState(readRoute);
  const [demo, setDemo] = useState<Demo | null>(null);

  useEffect(() => {
    get<Me | null>("/api/session").then(setMe, () => setMe(null));
    get<Demo>("/api/demo").then(setDemo, () => setDemo({ extractor: "", offline: false, plan: false, masks: [], ledger: "demo", buyer: "", users: [] }));
    const changed = () => { setRoute(readRoute()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);

  const signOut = useCallback(async () => {
    await send("DELETE", "/api/session").catch(() => undefined);
    setMe(null);
    window.location.hash = "";
  }, []);

  if (me === undefined || !demo) return null;
  if (me === null) return <SignIn users={demo.users} onDone={setMe} />;
  return <Desk key={me.email} me={me} demo={demo} route={route} onSignOut={signOut} />;
}

function Desk({ me, demo, route, onSignOut }: { me: Me; demo: Demo; route: string; onSignOut: () => void }) {
  const [rows, setRows] = useState<Summary[] | null>(null);
  const [problem, setProblem] = useState("");
  const reload = useCallback(() => get<Summary[]>("/api/invoices").then((found) => { setRows(found); setProblem(""); }, (error: Error) => setProblem(error.message)), []);
  const busy = rows !== null && working(rows).length > 0;
  useEffect(() => { void reload(); }, [reload]);
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(reload, 900);
    return () => clearInterval(timer);
  }, [busy, reload]);

  const opened = /^invoice\/(\d+)$/.exec(route);
  const link = (to: string, name: string, icon: React.ReactNode, count?: number) => (
    <a href={`#/${to}`} aria-current={route === to ? "page" : undefined} title={name}>{icon}<span>{name}</span>{count !== undefined && <b>{count}</b>}</a>
  );
  const reader = demo.offline ? "Read by fixed rules, no language model" : `Read by ${demo.extractor}, checked in code`;
  return (
    <div className={opened ? "app compact" : "app"}>
      <aside className="side">
        <a className="brand" href="#/" title={demo.buyer}><span className="logo"><CheckCheck size={17} strokeWidth={2.4} aria-hidden="true" /></span><span>{demo.buyer.replace(/ Inc\.?$/, "") || "Invoices"}</span></a>
        <nav>
          {link("", "Needs you", <InboxIcon size={18} strokeWidth={1.75} />, rows ? waiting(rows).length : undefined)}
          {link("passed", "Passed", <CircleCheck size={18} strokeWidth={1.75} />, rows ? passed(rows).length : undefined)}
          {link("aside", "Set aside", <Archive size={18} strokeWidth={1.75} />, rows ? aside(rows).length : undefined)}
          <p>Insight</p>
          {link("figures", "Figures", <ChartNoAxesColumn size={18} strokeWidth={1.75} />)}
          {link("accuracy", "Accuracy", <Target size={18} strokeWidth={1.75} />)}
          {me.can.includes("audit") && link("log", "Activity log", <ScrollText size={18} strokeWidth={1.75} />)}
        </nav>
        <p className="reader">{reader}{demo.plan && <>. <a href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">Manage usage</a></>}</p>
        <div className="me" title={`${me.name}, ${me.role}`}>
          <span className="face">{initials(me.name)}</span>
          <div><b>{me.name}</b><span>{me.role}</span></div>
          <button className="quiet" onClick={onSignOut} aria-label="Switch user" title="Switch user"><LogOut size={17} strokeWidth={1.75} aria-hidden="true" /></button>
        </div>
      </aside>
      {problem && !rows ? <main className="page"><p className="problem" role="alert">{problem}</p></main>
        : opened ? <Review key={opened[1]} id={Number(opened[1])} me={me} rows={rows ?? []} onChanged={reload} />
        : route === "log" && me.can.includes("audit") ? <Log /> : route === "accuracy" ? <Results /> : route === "figures" ? <Figures rows={rows ?? []} />
        : <Inbox key={route} me={me} rows={rows} view={VIEWS[route] ?? "open"} reload={reload} reader={reader} />}
    </div>
  );
}

const DOES: Record<string, string> = {
  clerk: "Uploads invoices",
  reviewer: "Corrects, and approves up to a limit",
  manager: "Also decides large and high-risk cases, exports and deletes",
  auditor: "Reads everything, changes nothing",
};

function SignIn({ users, onDone }: { users: DemoUser[]; onDone: (me: Me) => void }) {
  const [email, setEmail] = useState(users[2]?.email ?? "");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState("");
  const enter = (address: string, word: string) =>
    send<Me>("POST", "/api/session", { email: address, password: word }).then(onDone, (error: Error) => setProblem(error.message));
  return (
    <main className="signin">
      <div>
        <span className="logo"><CheckCheck size={22} strokeWidth={2.4} aria-hidden="true" /></span>
        <h1>Who is at the desk?</h1>
        <p>A demo on invented invoices. Each person may do something different.</p>
        <ul>
          {users.map((user) => (
            <li key={user.email}>
              <button onClick={() => enter(user.email, "demo")}><span className="face">{initials(user.name)}</span><span><strong>{user.name}</strong><small>{DOES[user.role]}</small></span><i>{user.role}</i></button>
            </li>
          ))}
        </ul>
        <details>
          <summary>Sign in with a password</summary>
          <form onSubmit={(event) => { event.preventDefault(); void enter(email, password); }}>
            <label>E-mail address<input value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></label>
            <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
            <button className="main">Sign in</button>
          </form>
        </details>
        {problem && <p className="problem" role="alert">{problem}</p>}
      </div>
    </main>
  );
}
