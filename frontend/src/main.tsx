import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import StaffPortal from "./StaffPortal";
import CandidateDelivery from "./delivery/CandidateDelivery";
import "./styles.css";

const { pathname, search, hash } = window.location;
const staffRoute = /^\/(admin|staff)(\/(?:candidates|categories|questions|exams|invitations|evaluations|reporting|analytics|settings))?\/?$/.exec(pathname);
const isDelivery = /^\/(?:assessment|invite)\/?$/.test(pathname);

if (staffRoute?.[2] === "/categories") {
  window.location.replace(`/admin/${search}#categories`);
} else if (staffRoute?.[1] === "staff") {
  window.location.replace(`/admin${staffRoute[2] ?? ""}/${search}${hash}`);
} else {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>{staffRoute ? <StaffPortal /> : isDelivery ? <CandidateDelivery /> : <App />}</React.StrictMode>
  );
}
