declare const protocol:{
  resolveRoute(command:string,payload?:unknown):readonly [method:string,route:string];
  requestBody(command:string,payload?:unknown):Record<string,unknown>|undefined;
};
export = protocol;
