import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import "./m1.css";
import "./m4.css";
import "./dashboard.css";

const root = document.getElementById("root");
if (!root) throw new Error("镜书界面缺少挂载节点");
createRoot(root).render(<StrictMode><App /></StrictMode>);
