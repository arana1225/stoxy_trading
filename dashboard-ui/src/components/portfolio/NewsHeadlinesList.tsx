"use client";

type NewsItem = {
    title?: string | null;
    excerpt?: string | null;
    source_url?: string | null;
    published_at?: string | null;
    safety_class?: string | null;
};

type Props = {
    items: NewsItem[];
};

function fmtRelativeAge(iso: string | null | undefined): string {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const hours = Math.floor((Date.now() - d.getTime()) / 3600000);
    if (hours < 1) return "< 1h ago";
    if (hours < 24) return `${hours}h ago`;
    const days = Math.floor(hours / 24);
    return `${days}d ago`;
}

function sourceDomain(url: string | null | undefined): string {
    if (!url) return "";
    try {
        return new URL(url).hostname.replace(/^www\./, "");
    } catch {
        return "";
    }
}

export function NewsHeadlinesList({ items }: Props) {
    const clean = items.filter((i) => i.safety_class === "clean");

    if (clean.length === 0) {
        return (
            <p className="news-empty">— no recent news in our index.</p>
        );
    }

    return (
        <ul className="news-list" aria-label="Recent news headlines">
            {clean.map((item, i) => {
                const domain = sourceDomain(item.source_url);
                const age = fmtRelativeAge(item.published_at);
                return (
                    <li key={i} className="news-item">
                        {item.source_url ? (
                            <a
                                href={item.source_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="news-title"
                            >
                                {item.title || "Untitled"}
                            </a>
                        ) : (
                            <span className="news-title">{item.title || "Untitled"}</span>
                        )}
                        {item.excerpt && (
                            <p className="news-excerpt">{item.excerpt}</p>
                        )}
                        <div className="news-meta">
                            {domain && <span className="news-source">{domain}</span>}
                            {age && <span className="news-age">{age}</span>}
                        </div>
                    </li>
                );
            })}
        </ul>
    );
}
