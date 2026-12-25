import { useCallback, useEffect, useState } from "react";
import { type Demo, type DemoUser, type Me, get, send } from "./api";
import { Figures } from "./Figures";
import { Inbox } from "./Inbox";
import { Log } from "./Log";
import { Results } from "./Results";
import { Review } from "./Review";

const readRoute = () => window.location.hash.replace(/^#\/?/, "");

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [route, setRoute] = useState(readRoute);
  const [demo, setDemo] = useState<Demo | null>(null);

  useEffect(() => {
    get<Me | null>("/api/session").then(setMe, () => setMe(null));
    get<Demo>("/api/demo").then(setDemo, () => setDemo({ extractor: "", offline: false, masks: [], ledger: "demo", users: [] }));
    const changed = () => setRoute(readRoute());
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

  const opened = /^invoice\/(\d+)$/.exec(route);
  return (
    <div className="app">
      <header className="bar">
        <a className="home" href="#/">Invoices</a>
        {me.can.includes("audit") && <a href="#/log" aria-current={route === "log" ? "page" : undefined}>Activity log</a>}
        <a href="#/figures" aria-current={route === "figures" ? "page" : undefined}>Figures</a>
        <a href="#/accuracy" aria-current={route === "accuracy" ? "page" : undefined}>Accuracy</a>
        <span className="mode">{demo.offline ? "Offline mode: values are found by fixed rules for the sample layouts, not by a language model" : `Values are found by ${demo.extractor} and checked in code`}</span>
        <span className="who">{me.name}, {me.role}</span>
        <button className="plain" onClick={signOut}>Switch user</button>
      </header>
      {opened ? <Review key={opened[1]} id={Number(opened[1])} me={me} /> : route === "log" && me.can.includes("audit") ? <Log /> : route === "accuracy" ? <Results /> : route === "figures" ? <Figures /> : <Inbox me={me} />}
    </div>
  );
}

const DOES: Record<string, string> = {
  clerk: "uploads invoices",
  reviewer: "corrects, and approves up to a limit",
  manager: "also decides large and high-risk cases, exports and deletes",
  auditor: "reads everything, changes nothing",
};

function SignIn({ users, onDone }: { users: DemoUser[]; onDone: (me: Me) => void }) {
  const [email, setEmail] = useState(users[2]?.email ?? "");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState("");
  const enter = (address: string, word: string) =>
    send<Me>("POST", "/api/session", { email: address, password: word }).then(onDone, (error: Error) => setProblem(error.message));
  return (
    <main className="signin">
      <h1>Who is at the desk?</h1>
      <p>This is a demo on synthetic invoices. Each person may do something different.</p>
      <ul>
        {users.map((user) => (
          <li key={user.email}>
            <button onClick={() => enter(user.email, "demo")}><strong>{user.name}</strong> {DOES[user.role]}</button>
          </li>
        ))}
      </ul>
      <details>
        <summary>Sign in with a password</summary>
        <form onSubmit={(event) => { event.preventDefault(); void enter(email, password); }}>
          <label>E-mail address<input value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></label>
          <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
          <button className="act">Sign in</button>
        </form>
      </details>
      {problem && <p className="problem" role="alert">{problem}</p>}
    </main>
  );
}
