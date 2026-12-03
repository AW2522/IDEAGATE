import { useState } from "react";
import { getToken, setToken } from "./api";
import { IdeasPage } from "./IdeasPage";
import { LoginPage } from "./LoginPage";
import { ProfilePage } from "./ProfilePage";

type Tab = "profile" | "ideas";

export function App() {
  const [token, setTokenState] = useState(getToken());
  const [tab, setTab] = useState<Tab>("profile");

  if (!token) {
    return (
      <LoginPage
        onLoggedIn={(t) => {
          setToken(t);
          setTokenState(t);
        }}
      />
    );
  }

  return (
    <div className="layout">
      <header>
        <strong>IdeaGate</strong>
        <nav>
          {(["profile", "ideas"] as const).map((t) => (
            <button
              key={t}
              className={tab === t ? "tab active" : "tab"}
              onClick={() => setTab(t)}
            >
              {t === "profile" ? "Profile" : "Ideas"}
            </button>
          ))}
          <button
            className="link"
            onClick={() => {
              setToken(null);
              setTokenState(null);
            }}
          >
            Log out
          </button>
        </nav>
      </header>
      {tab === "profile" ? <ProfilePage /> : <IdeasPage />}
    </div>
  );
}
