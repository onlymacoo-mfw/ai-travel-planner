import { Link } from "react-router-dom";

export function NotFound() {
  return (
    <div className="notfound">
      <h1>404</h1>
      <h3>页面不存在</h3>
      <p className="muted mt-8">你访问的页面可能已移动或被删除。</p>
      <Link to="/" className="btn btn-primary mt-16">返回工作台</Link>
    </div>
  );
}
