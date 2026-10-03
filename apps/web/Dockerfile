FROM node:24-slim
WORKDIR /app
COPY package.json ./
RUN npm install
COPY . .
# Non-root runtime using the image-provided `node` user. The working tree
# (incl. the .next build cache) is owned by that user; no root-only
# assumption remains in the image itself.
RUN chown -R node:node /app
EXPOSE 3000
USER node
CMD ["npm", "run", "dev"]
