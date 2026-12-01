export default function StoryExample() {
  return <article className="spread" aria-label="镜书如何把一段原文拆成镜头">
    <div className="spread-head"><span>一段原文</span><span>拆成三个镜头</span></div>
    <p className="source">雨下到第三天，<mark>林晚才把那封信从抽屉最里面拿出来。</mark>信封上的邮戳已经洇开了，<mark className="secondary-mark">只剩一个“渝”字还看得清。</mark></p>
    <div className="strip">
      <figure className="shot-mini">
        <div className="frame"><svg viewBox="0 0 160 90" aria-hidden="true">
          <line x1="0" y1="62" x2="160" y2="62" /><rect x="28" y="22" width="34" height="40" />
          <rect x="40" y="32" width="10" height="12" className="window-light" /><rect x="88" y="14" width="44" height="48" />
          <path d="M8 4l-4 14M30 2l-4 14M120 6l-4 14M146 2l-4 14M70 70l-4 14M102 72l-4 14" />
        </svg></div>
        <figcaption><b>远景</b><span>老城区下着雨，只有一扇窗亮着灯。</span></figcaption>
      </figure>
      <figure className="shot-mini vf">
        <div className="frame"><svg viewBox="0 0 160 90" aria-hidden="true">
          <path d="M0 70h160" /><rect x="34" y="40" width="92" height="30" />
          <path d="M70 40v-6h20v6" /><circle cx="112" cy="26" r="13" /><path d="M98 52c4-6 10-10 16-12" />
        </svg></div>
        <figcaption><b>近景</b><span>林晚拉开抽屉，手停在信封上。</span></figcaption>
      </figure>
      <figure className="shot-mini">
        <div className="frame"><svg viewBox="0 0 160 90" aria-hidden="true">
          <rect x="22" y="12" width="116" height="66" /><circle cx="80" cy="45" r="20" />
          <circle cx="80" cy="45" r="14" /><path d="M74 40h12M80 40v12" />
        </svg></div>
        <figcaption><b>特写</b><span>邮戳洇开了，只剩“渝”字清楚。</span></figcaption>
      </figure>
    </div>
  </article>;
}
