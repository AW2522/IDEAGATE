import { useState } from "react";
import { getToken, setToken } from "./api";
import { ComparePage } from "./ComparePage";
import { DiscoverPage } from "./DiscoverPage";
import { IdeasPage } from "./IdeasPage";
import { LoginPage } from "./LoginPage";
import { ProfilePage } from "./ProfilePage";
import { type Page, useRoute } from "./route";
import { ValidatePage } from "./ValidatePage";

const NAV: { page: Page; label: string }[] = [
  { page: "validate", label: "Validate" },
  { page: "discover", label: "Discover" },
  { page: "ideas", label: "My ideas" },
  { page: "compare", label: "Compare" },
  { page: "profile", label: "Profile" },
];

export function App() {
  const [token, setTokenState] = useState(getToken());
  const route = useRoute();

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
    <div className="shell">
      <nav className="sidebar" aria-label="Main">
        <span className="brand">IdeaGate</span>
        {NAV.map((n) => (
          <a
            key={n.page}
            href={`#/${n.page}`}
            aria-current={route.page === n.page ? "page" : undefined}
          >
            {n.label}
          </a>
        ))}
        <div className="who">
          <button
            className="linkbtn"
            onClick={() => {
              setToken(null);
              setTokenState(null);
            }}
          >
            Log out
          </button>
        </div>
      </nav>
      <main className="content">
        {route.page === "validate" && <ValidatePage key={route.params.toString()} route={route} />}
        {route.page === "discover" && <DiscoverPage route={route} />}
        {route.page === "ideas" && <IdeasPage />}
        {route.page === "compare" && <ComparePage />}
        {route.page === "profile" && <ProfilePage />}
      </main>
    </div>
  );
}
