"use client";

// 顶部这一条（品牌 + 导航）——和 4.4 长得一模一样，只是"跳页面"换了写法：
// 4.4 我们手搓 useRoute()，靠 onClick 调 navigate()、自己监听 popstate；
// Next.js 替我们写好了那一摊，这里只用：
//   - <Link href="/..."> 表示"点这里跳到那一页"
//   - usePathname() 告诉我们"现在地址栏长什么样"（用来高亮当前页）
// 因为用到了 usePathname、要在浏览器里跑，所以顶上标了 "use client"。
import Link from "next/link";
import { usePathname } from "next/navigation";

export default function Nav() {
  const pathname = usePathname();
  const items = [
    { href: "/", label: "主页" },
    { href: "/text-lab", label: "工作台" },
    { href: "/jobs", label: "任务" },
    { href: "/history", label: "历史" },
    { href: "/dashboard", label: "看板" },
    { href: "/models", label: "模型" },
  ];

  return (
    <div className="hero-topline">
      <p className="brand-eyebrow">TextLab</p>
      <nav className="inline-links hero-nav">
        {items.map((it) => {
          const active =
            it.href === "/" ? pathname === "/" : pathname.startsWith(it.href);
          return (
            <Link
              key={it.href}
              href={it.href}
              className={"nav-link" + (active ? " active" : "")}
              aria-current={active ? "page" : undefined}
            >
              {it.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
