import { ClaimPage } from "./ClaimPage";
import { InstructionsPage } from "./InstructionsPage";
import { QueuePage } from "./QueuePage";
import { ThemeSelector } from "./ThemeSelector";

function page(path: string) {
  if (path === "/") return <QueuePage />;
  if (path === "/instructions") return <InstructionsPage />;
  const claimId = /^\/claims\/([\w-]+)$/.exec(path)?.[1];
  if (claimId) return <ClaimPage claimId={claimId} />;
  return (
    <div className="page-title">
      <h1>Page not found</h1>
      <p>
        <a href="/">Back to the queue</a>
      </p>
    </div>
  );
}

export function App() {
  const path = window.location.pathname;
  const links = [
    { href: "/", label: "Queue" },
    { href: "/instructions", label: "Agent instructions" },
  ];

  return (
    <>
      <header className="header">
        <a className="brand" href="/">
          <span className="brand-name">UnderCover</span>
          <span className="tagline">Travel insurance claims</span>
        </a>
        <div className="header-controls">
          <nav className="nav" aria-label="Main">
            {links.map((link) => (
              <a
                key={link.href}
                href={link.href}
                aria-current={link.href === path ? "page" : undefined}
              >
                {link.label}
              </a>
            ))}
          </nav>
          <ThemeSelector />
        </div>
      </header>
      <main>{page(path)}</main>
    </>
  );
}
