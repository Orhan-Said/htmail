/* The few pictures the interface draws. Decoration only: the button around
   one always has a name of its own. */

const ICON_PATHS = {
  star: "M8 1.8l1.9 3.9 4.3.6-3.1 3 .7 4.2L8 11.5l-3.8 2 .7-4.2-3.1-3"
    + " 4.3-.6z",
  tag: "M2 2.5h5.2l6.6 6.6-4.7 4.7L2.5 7.2zM5.1 5.6h.01",
  filter: "M2 3.5h12M4.5 8h7M6.8 12.5h2.4",
  cross: "M4 4l8 8M12 4l-8 8",
};

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("class", `icon icon-${name}`);
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", ICON_PATHS[name]);
  svg.append(path);
  return svg;
}

function iconButton(className, name, label) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `icon-only ${className}`;
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(icon(name));
  return button;
}
