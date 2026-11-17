import type { Claim } from "./api";
import { claimType, money } from "./format";

export function ClaimDetails({ claim }: Readonly<{ claim: Claim }>) {
  return (
    <section className="panel stack" aria-labelledby="claim-heading">
      <h2 id="claim-heading">The claim</h2>
      <blockquote className="story">{claim.story}</blockquote>

      <table className="items">
        <caption className="muted">Items claimed</caption>
        <thead>
          <tr>
            <th>Item</th>
            <th>Category</th>
            <th className="amount">Amount</th>
          </tr>
        </thead>
        <tbody>
          {claim.items.map((item) => (
            <tr key={item.description}>
              <td>{item.description}</td>
              <td>{claimType(item.category)}</td>
              <td className="amount mono">{money(item.amount)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row" colSpan={2}>
              Total claimed
            </th>
            <td className="amount mono">{money(claim.amount_claimed)}</td>
          </tr>
        </tfoot>
      </table>

      <div className="stack">
        <h3>Documents</h3>
        {claim.documents.map((attachment) => (
          <details key={attachment.name} className="document">
            <summary>
              {attachment.name}{" "}
              <span className="muted">({claimType(attachment.type)})</span>
            </summary>
            <p>{attachment.content}</p>
          </details>
        ))}
      </div>
    </section>
  );
}
