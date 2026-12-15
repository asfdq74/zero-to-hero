import Nav from "./Nav.jsx";
import PageHeading from "./PageHeading.jsx";

export default function PageHero({ title, subtitle }) {
  return (
    <article className="hero-stage panel-full">
      <Nav />
      <PageHeading title={title} subtitle={subtitle} />
    </article>
  );
}
